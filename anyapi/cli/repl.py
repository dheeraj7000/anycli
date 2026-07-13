"""Interactive REPL using prompt_toolkit."""
import asyncio
import os
import sys
from pathlib import Path
from typing import Any

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import Completer, Completion, PathCompleter
from prompt_toolkit.formatted_text import HTML
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.patch_stdout import patch_stdout
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.text import Text

from anyapi.cli.client import DaemonClient
from anyapi.cli.commands import (
    AUTH_HELP, HELP_TEXT, ParsedInput,
    expand_at_references, parse_input,
)
from anyapi.cli.render import StreamRenderer


SLASH_COMMANDS = [
    "/new", "/clear", "/save", "/load", "/list",
    "/file", "/stats", "/health", "/auth", "/help",
    "/quit", "/exit",
]


class _ReplCompleter(Completer):
    """Complete slash commands at start of line and file paths after @ or /file/load."""

    def __init__(self):
        self._path = PathCompleter(expanduser=True)

    def get_completions(self, document, complete_event):
        text = document.text_before_cursor
        # Slash command at start of line
        if text.startswith("/") and " " not in text:
            for cmd in SLASH_COMMANDS:
                if cmd.startswith(text):
                    yield Completion(cmd, start_position=-len(text))
            return
        # @path completion
        before = document.get_word_before_cursor(WORD=True)
        if before.startswith("@"):
            from prompt_toolkit.document import Document
            sub = Document(before[1:], cursor_position=len(before) - 1)
            for c in self._path.get_completions(sub, complete_event):
                yield Completion(c.text, start_position=c.start_position)


class Repl:
    def __init__(self, client: DaemonClient, console: Console | None = None, history_path: Path | None = None, provider_name: str = "deepseek"):
        self.client = client
        self.console = console or Console()
        self.provider_name = provider_name
        history_path = history_path or Path.home() / ".local/share/anyapi/history"
        history_path.parent.mkdir(parents=True, exist_ok=True)
        kb = KeyBindings()

        @kb.add("c-d")
        def _(event):
            event.app.exit()

        self.session: PromptSession[str] = PromptSession(
            history=FileHistory(str(history_path)),
            completer=_ReplCompleter(),
            key_bindings=kb,
            multiline=False,
        )
        self._pending_file_inline: list[str] = []

    async def _request(self, method: str, params: dict | None = None):
        events = []
        async for ev in self.client.send_request(method, params or {}):
            events.append(ev)
        return events

    async def _show_stats(self):
        events = await self._request("stats")
        for ev in events:
            if ev.event == "done":
                d = ev.data
                self.console.print(
                    Panel(
                        Text.from_markup(
                            f"[bold]Hour:[/bold] {d.get('hour_remaining')} left   "
                            f"[bold]Day:[/bold] {d.get('day_remaining')} left   "
                            f"[bold]Burst:[/bold] {d.get('burst_usage')}   "
                            f"[bold]Backoff:[/bold] {d.get('backoff', 0):.0f}s\n"
                            f"[dim]Active conversation:[/dim] {d.get('active_conversation')}  "
                            f"[dim]Turns:[/dim] {d.get('active_turns')}"
                        ),
                        title="Rate limit",
                        border_style="cyan",
                    )
                )

    async def _show_health(self):
        events = await self._request("health")
        for ev in events:
            if ev.event == "done":
                d = ev.data
                color = "green" if d.get("ok") else "red"
                self.console.print(Panel(str(d), title="Health", border_style=color))
            elif ev.event == "error":
                self.console.print(f"[red]health error: {ev.data}[/red]")

    async def _list(self):
        events = await self._request("list_conversations")
        for ev in events:
            if ev.event == "done":
                convs = ev.data.get("conversations", [])
                if not convs:
                    self.console.print("[dim](no saved conversations)[/dim]")
                    return
                for c in convs:
                    self.console.print(f"  [cyan]{c['id'][:12]}[/cyan]  {c['title']}")

    async def _load(self, ref: str):
        events = await self._request("load_conversation", {"id": ref})
        for ev in events:
            if ev.event == "done":
                self.console.print(f"[green]Loaded:[/green] {ev.data['title']} ({ev.data['turns']} turns)")
                self.console.print("[yellow]Note:[/yellow] DeepSeek browser tab still shows the previous chat. Use /new for a fresh DeepSeek context.")
            elif ev.event == "error":
                self.console.print(f"[red]{ev.data.get('message')}[/red]")

    async def _save(self, name: str | None):
        events = await self._request("save_conversation", {"name": name} if name else {})
        for ev in events:
            if ev.event == "done":
                self.console.print(f"[green]Saved:[/green] {ev.data['title']}  (id={ev.data['id'][:8]})")

    async def _new(self):
        events = await self._request("new_chat")
        for ev in events:
            if ev.event == "done":
                self.console.print(f"[green]New chat started[/green] (conv {ev.data.get('conv_id', '?')[:8]})")
            elif ev.event == "error":
                self.console.print(f"[red]{ev.data.get('message')}[/red]")

    async def _ask(self, prompt_text: str):
        rewritten, included, warnings = expand_at_references(prompt_text, cwd=Path.cwd())
        for w in warnings:
            self.console.print(f"[yellow]warn:[/yellow] {w}")
        if included:
            self.console.print(f"[dim]inlined {len(included)} file(s)[/dim]")

        # Streaming with rich
        try:
            with StreamRenderer(self.console) as r:
                async for ev in self.client.send_request("ask", {"prompt": rewritten}):
                    if ev.event == "status":
                        # Could show a spinner; keep quiet for now
                        pass
                    elif ev.event == "token":
                        r.add(ev.data)
                    elif ev.event == "done":
                        # Final flush happens on context exit
                        break
                    elif ev.event == "error":
                        d = ev.data if isinstance(ev.data, dict) else {}
                        kind = d.get("kind", "INTERNAL")
                        msg = d.get("message", "unknown error")
                        debug_path = d.get("debug_path")
                        retry_after = d.get("retry_after")
                        extra = ""
                        if debug_path:
                            extra += f"\n[dim]Debug screenshot: {debug_path}[/dim]"
                        if retry_after:
                            extra += f"\n[dim]Retry after ~{retry_after:.0f}s[/dim]"
                        # We're inside Live; exit first so the panel prints below.
                        raise _DisplayError(kind, msg, extra)
        except _DisplayError as e:
            self.console.print(Panel(f"{e.message}{e.extra}", title=f"[red]{e.kind}[/red]", border_style="red"))

    async def run(self):
        display_name = self.provider_name.capitalize()
        self.console.print(
            Panel(
                Text.from_markup(
                    f"[bold]AnyCLI API Client[/bold] — [cyan]{display_name}[/cyan]\n"
                    "Type a prompt, or /help for commands. Ctrl-D to exit.\n"
                    "[dim]@path/to/file inlines a file. /stats for rate budget.[/dim]"
                ),
                border_style="cyan",
            )
        )

        while True:
            try:
                with patch_stdout():
                    raw = await self.session.prompt_async(HTML("<ansicyan>›</ansicyan> "))
            except (EOFError, KeyboardInterrupt):
                self.console.print("\n[dim]bye[/dim]")
                return

            parsed = parse_input(raw)
            if not parsed.is_command and not (parsed.prompt or "").strip():
                continue

            try:
                if parsed.is_command:
                    await self._handle_command(parsed)
                else:
                    prompt_text = parsed.prompt
                    if self._pending_file_inline:
                        prefix = " ".join(f"@{p}" for p in self._pending_file_inline)
                        prompt_text = f"{prefix} {prompt_text}".strip()
                        self._pending_file_inline = []
                    await self._ask(prompt_text)
            except EOFError:
                self.console.print("[dim]bye[/dim]")
                return
            except KeyboardInterrupt:
                continue
            except Exception as e:
                self.console.print(f"[red]error:[/red] {e}")

    async def _handle_command(self, parsed: ParsedInput):
        cmd = parsed.command
        args = parsed.args or []
        if cmd in ("quit", "exit"):
            raise EOFError
        elif cmd == "help":
            self.console.print(HELP_TEXT)
        elif cmd == "clear":
            os.system("clear" if os.name != "nt" else "cls")
        elif cmd == "stats":
            await self._show_stats()
        elif cmd == "health":
            await self._show_health()
        elif cmd == "list":
            await self._list()
        elif cmd == "new":
            await self._new()
        elif cmd == "save":
            name = " ".join(args) if args else None
            await self._save(name)
        elif cmd == "load":
            if not args:
                self.console.print("[red]usage: /load <id-or-prefix>[/red]")
                return
            await self._load(args[0])
        elif cmd == "file":
            if not args:
                self.console.print("[red]usage: /file <path>[/red]")
                return
            inline_prompt = " ".join(f"@{a}" for a in args)
            # Stage as the prompt — user provides the actual question on the next line.
            self.console.print(f"[dim]Inlined into next prompt. Type the question now.[/dim]")
            self._pending_file_inline = list(args)
        elif cmd == "auth":
            self.console.print(AUTH_HELP)
        else:
            self.console.print(f"[red]Unknown command: /{cmd}[/red]")


class _DisplayError(Exception):
    def __init__(self, kind: str, message: str, extra: str = ""):
        self.kind = kind
        self.message = message
        self.extra = extra
        super().__init__(message)
