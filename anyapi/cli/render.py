"""Rich-based streaming renderer.

Buffers tokens and re-renders the response as Markdown using rich.Live.
Flushes on a min interval so we don't hammer the terminal.
"""
import time
from contextlib import contextmanager

from rich.console import Console
from rich.live import Live
from rich.markdown import Markdown


class StreamRenderer:
    def __init__(self, console: Console, min_interval_ms: int = 150):
        self.console = console
        self.min_interval = min_interval_ms / 1000.0
        self._buffer = ""
        self._last_render = 0.0
        self._live: Live | None = None

    def __enter__(self):
        self._buffer = ""
        self._last_render = 0.0
        self._live = Live(Markdown(""), console=self.console, refresh_per_second=10, transient=False)
        self._live.__enter__()
        return self

    def __exit__(self, exc_type, exc, tb):
        # Final flush
        if self._live:
            self._live.update(Markdown(self._buffer or " "))
            self._live.__exit__(exc_type, exc, tb)
            self._live = None

    def add(self, delta: str):
        if not delta:
            return
        self._buffer += delta
        now = time.time()
        if now - self._last_render >= self.min_interval:
            self._last_render = now
            if self._live:
                self._live.update(Markdown(self._buffer))

    @property
    def text(self) -> str:
        return self._buffer


@contextmanager
def plain_renderer(console: Console):
    """Fallback: streaming plain-text to stdout (no Markdown re-render)."""
    class _Plain:
        text = ""
        def add(self, delta: str):
            self.text += delta
            console.file.write(delta)
            console.file.flush()
    p = _Plain()
    yield p
    console.file.write("\n")
    console.file.flush()
