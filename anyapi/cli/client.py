import anyio
import json
import logging
from pathlib import Path
from typing import AsyncIterator

from anyapi.shared.protocol import Request, ResponseEvent

logger = logging.getLogger(__name__)

class DaemonClient:
    def __init__(self, socket_path: Path):
        self.socket_path = socket_path

    async def send_request(self, method: str, params: dict = None) -> AsyncIterator[ResponseEvent]:
        req = Request(method=method, params=params or {})
        logger.info(f"Connecting to {self.socket_path}...")
        try:
            async with await anyio.connect_unix(str(self.socket_path)) as client:
                logger.info("Connected. Sending request...")
                await client.send(json.dumps(req.model_dump()).encode() + b"\n")
                buffer = b""
                async for chunk in client:
                    buffer += chunk
                    while b"\n" in buffer:
                        line, buffer = buffer.split(b"\n", 1)
                        if not line:
                            continue
                        data = json.loads(line.decode())
                        event = ResponseEvent.model_validate(data)
                        yield event
                        if event.event in ("done", "error"):
                            return
        except Exception as e:
            logger.error(f"Connection failed: {e}")
            raise
