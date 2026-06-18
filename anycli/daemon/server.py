import anyio
import json
import logging
import os
from pathlib import Path

from anycli.daemon.ratelimit import Limiter
from anycli.daemon.conversation import ConversationManager, Turn
from anycli.providers.base import ChatProvider
from anycli.shared.protocol import Request, ResponseEvent
from anycli.shared.errors import DaemonError, INTERNAL, RATE_LIMITED

logger = logging.getLogger(__name__)


class DaemonServer:
    def __init__(
        self,
        provider: ChatProvider,
        limiter: Limiter,
        conv_manager: ConversationManager,
        socket_path: Path,
    ):
        self.provider = provider
        self.limiter = limiter
        self.conv_manager = conv_manager
        self.socket_path = socket_path
        self._shutdown_event: anyio.Event | None = None

        if not self.conv_manager.active_conversation:
            self.conv_manager.new_conversation()

    async def _send(self, client, event: ResponseEvent) -> bool:
        try:
            await client.send(json.dumps(event.model_dump()).encode() + b"\n")
            return True
        except (anyio.BrokenResourceError, anyio.ClosedResourceError, BrokenPipeError):
            return False

    async def _send_error(self, client, req_id: str, err: DaemonError | Exception):
        if isinstance(err, DaemonError):
            data = err.to_dict()
        else:
            data = {"kind": INTERNAL, "message": str(err)}
        await self._send(client, ResponseEvent(id=req_id, event="error", data=data))

    async def handle_client(self, client):
        logger.info("Client connected")
        try:
            buffer = b""
            async for chunk in client:
                buffer += chunk
                while b"\n" in buffer:
                    line, buffer = buffer.split(b"\n", 1)
                    if not line.strip():
                        continue
                    data = None
                    try:
                        data = json.loads(line.decode())
                        req = Request.model_validate(data)
                        await self.dispatch(req, client)
                    except (anyio.BrokenResourceError, anyio.ClosedResourceError, BrokenPipeError):
                        logger.info("Client disconnected mid-request")
                        return
                    except SystemExit:
                        raise
                    except Exception as e:
                        logger.error(f"Error handling request: {e}", exc_info=True)
                        rid = data.get("id", "unknown") if isinstance(data, dict) else "unknown"
                        try:
                            await self._send_error(client, rid, e)
                        except (anyio.BrokenResourceError, anyio.ClosedResourceError, BrokenPipeError):
                            return
        except (anyio.BrokenResourceError, anyio.ClosedResourceError, BrokenPipeError):
            logger.info("Client connection dropped")
        except SystemExit:
            raise
        except Exception as e:
            logger.error(f"Unhandled in handle_client: {e}", exc_info=True)

    async def dispatch(self, req: Request, client):
        method = req.method
        params = req.params or {}

        if method == "ask":
            await self._handle_ask(req, client, params)
        elif method == "new_chat":
            try:
                await self.provider.new_chat()
                self.conv_manager.new_conversation()
                await self._send(client, ResponseEvent(
                    id=req.id, event="done",
                    data={
                        "message": "New chat started",
                        "conv_id": self.conv_manager.active_conversation.id,
                        "provider": self.provider.PROVIDER_NAME,
                    }
                ))
            except DaemonError as e:
                await self._send_error(client, req.id, e)
        elif method == "stats":
            stats = self.limiter.stats()
            stats["provider"] = self.provider.PROVIDER_NAME
            stats["active_conversation"] = self.conv_manager.active_conversation.id if self.conv_manager.active_conversation else None
            stats["active_turns"] = len(self.conv_manager.active_conversation.turns) if self.conv_manager.active_conversation else 0
            await self._send(client, ResponseEvent(id=req.id, event="done", data=stats))
        elif method == "health":
            h = await self.provider.health_check()
            await self._send(client, ResponseEvent(id=req.id, event="done", data=h))
        elif method == "list_conversations":
            await self._send(client, ResponseEvent(id=req.id, event="done", data={"conversations": self.conv_manager.list_conversations()}))
        elif method == "load_conversation":
            conv_id = params.get("id") or params.get("name")
            conv = self.conv_manager.load_conversation(conv_id)
            if conv is None:
                await self._send_error(client, req.id, DaemonError(INTERNAL, f"Conversation {conv_id!r} not found"))
            else:
                # Navigate browser to saved URL if available
                if conv.chat_url:
                    try:
                        await self.provider.page.goto(conv.chat_url, wait_until="domcontentloaded", timeout=20_000)
                        await self.provider._wait_for_composer()
                    except Exception as e:
                        logger.warning(f"Could not restore conversation URL: {e}")
                await self._send(client, ResponseEvent(id=req.id, event="done", data={"id": conv.id, "title": conv.title, "turns": len(conv.turns)}))
        elif method == "current_conversation":
            c = self.conv_manager.active_conversation
            if c is None:
                await self._send(client, ResponseEvent(id=req.id, event="done", data=None))
            else:
                await self._send(
                    client,
                    ResponseEvent(
                        id=req.id,
                        event="done",
                        data={
                            "id": c.id,
                            "title": c.title,
                            "turns": [{"role": t.role, "text": t.text, "timestamp": t.timestamp} for t in c.turns],
                        },
                    ),
                )
        elif method == "save_conversation":
            name = params.get("name")
            if name and self.conv_manager.active_conversation:
                self.conv_manager.active_conversation.title = name
            self.conv_manager.save_conversation()
            await self._send(client, ResponseEvent(id=req.id, event="done", data={"id": self.conv_manager.active_conversation.id, "title": self.conv_manager.active_conversation.title}))
        elif method == "reload_auth":
            try:
                await self.provider._inject_auth()
                await self.provider.page.goto(self.provider.config.url, wait_until="domcontentloaded")
                await self.provider._post_nav_checks()
                await self._send(client, ResponseEvent(id=req.id, event="done", data={"message": "Auth reloaded"}))
            except DaemonError as e:
                await self._send_error(client, req.id, e)
        elif method == "shutdown":
            await self._send(client, ResponseEvent(id=req.id, event="done", data={"message": "shutting down"}))
            if self._shutdown_event:
                self._shutdown_event.set()
        else:
            await self._send_error(client, req.id, DaemonError(INTERNAL, f"Unknown method: {method}"))

    async def _handle_ask(self, req: Request, client, params: dict):
        prompt = params.get("prompt", "")
        client_alive = True
        try:
            # Signal rate-limit wait
            if not await self._send(client, ResponseEvent(id=req.id, event="status", data={"stage": "waiting_for_rate_limit"})):
                return
            try:
                await self.limiter.acquire(max_wait_s=60)
            except RuntimeError as e:
                await self._send_error(client, req.id, DaemonError(RATE_LIMITED, str(e), retry_after=self.limiter.next_available_in()))
                return

            self.conv_manager.active_conversation.turns.append(Turn(role="user", text=prompt))

            if not await self._send(client, ResponseEvent(id=req.id, event="status", data={"stage": "typing"})):
                # Client disconnected after we appended the user turn — roll it back
                self.conv_manager.active_conversation.turns.pop()
                return

            full_text = []
            async for token in self.provider.send(prompt):
                full_text.append(token)
                if client_alive:
                    client_alive = await self._send(client, ResponseEvent(id=req.id, event="token", data=token))

            self.limiter.record_success()
            reply_text = "".join(full_text)
            self.conv_manager.active_conversation.turns.append(Turn(role="assistant", text=reply_text))

            # Capture the current URL so /load can restore context after daemon restart
            if not self.conv_manager.active_conversation.chat_url:
                try:
                    self.conv_manager.active_conversation.chat_url = self.provider.page.url
                except Exception:
                    pass

            if len(self.conv_manager.active_conversation.turns) <= 2:
                self.conv_manager.active_conversation.title = (prompt[:30] + "...") if len(prompt) > 30 else prompt

            self.conv_manager.save_conversation()

            if client_alive:
                await self._send(client, ResponseEvent(id=req.id, event="done", data={"text": reply_text, "chars": len(reply_text)}))
        except DaemonError as e:
            logger.warning(f"DaemonError in ask: {e}")
            self.limiter.record_failure(kind=e.kind)
            # Roll back the user turn that never got an assistant reply
            if self.conv_manager.active_conversation.turns and self.conv_manager.active_conversation.turns[-1].role == "user":
                self.conv_manager.active_conversation.turns.pop()
            await self._send_error(client, req.id, e)
        except Exception as e:
            logger.error(f"Internal error in ask: {e}", exc_info=True)
            self.limiter.record_failure()
            if self.conv_manager.active_conversation.turns and self.conv_manager.active_conversation.turns[-1].role == "user":
                self.conv_manager.active_conversation.turns.pop()
            await self._send_error(client, req.id, e)

    async def run(self):
        if self.socket_path.exists():
            self.socket_path.unlink()
        logger.info(f"Starting server on {self.socket_path}")
        self._shutdown_event = anyio.Event()
        # Set restrictive umask so the socket is created owner-only (0o600)
        old_umask = os.umask(0o177)
        try:
            listener = await anyio.create_unix_listener(str(self.socket_path))
        finally:
            os.umask(old_umask)
        try:
            async with listener:
                logger.info("Server listener ready.")
                async with anyio.create_task_group() as tg:
                    tg.start_soon(listener.serve, self.handle_client)
                    await self._shutdown_event.wait()
                    tg.cancel_scope.cancel()
        finally:
            if self.socket_path.exists():
                self.socket_path.unlink()
