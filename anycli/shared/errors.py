"""Error kinds shared between daemon and CLI."""

class DaemonError(Exception):
    """Structured error raised inside the daemon; serialized to the client."""

    def __init__(self, kind: str, message: str, *, retry_after: float | None = None, debug_path: str | None = None):
        self.kind = kind
        self.message = message
        self.retry_after = retry_after
        self.debug_path = debug_path
        super().__init__(f"[{kind}] {message}")

    def to_dict(self) -> dict:
        d = {"kind": self.kind, "message": self.message}
        if self.retry_after is not None:
            d["retry_after"] = self.retry_after
        if self.debug_path is not None:
            d["debug_path"] = self.debug_path
        return d


# Canonical error kinds (keep CLI in sync with this list)
SESSION_EXPIRED = "SESSION_EXPIRED"
WAF_CHALLENGE = "WAF_CHALLENGE"
CAPTCHA = "CAPTCHA"
RATE_LIMITED = "RATE_LIMITED"
SELECTOR_BROKEN = "SELECTOR_BROKEN"
NETWORK = "NETWORK"
TIMEOUT = "TIMEOUT"
INTERNAL = "INTERNAL"
