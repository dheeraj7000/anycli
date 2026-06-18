import asyncio
import json
import os
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class TokenBucket:
    capacity: float
    refill_rate: float  # tokens per second
    tokens: float
    last_update: float

    def consume(self, amount: float = 1.0) -> bool:
        now = time.time()
        delta = now - self.last_update
        self.tokens = min(self.capacity, self.tokens + delta * self.refill_rate)
        self.last_update = now
        if self.tokens >= amount:
            self.tokens -= amount
            return True
        return False

    def refund(self, amount: float = 1.0) -> None:
        self.tokens = min(self.capacity, self.tokens + amount)

    def wait_time(self, amount: float = 1.0) -> float:
        now = time.time()
        delta = now - self.last_update
        current_tokens = min(self.capacity, self.tokens + delta * self.refill_rate)
        if current_tokens >= amount:
            return 0
        return (amount - current_tokens) / self.refill_rate


@dataclass
class LimiterConfig:
    min_spacing_s: float = 3.0
    hour_cap: int = 60
    day_cap: int = 300
    burst_window_s: int = 60
    burst_cap: int = 5


class Limiter:
    def __init__(self, config: LimiterConfig, state_path: Optional[Path] = None):
        self.config = config
        self.state_path = state_path

        self.last_request_at = 0.0
        self.hour_bucket = TokenBucket(config.hour_cap, config.hour_cap / 3600, config.hour_cap, time.time())
        self.day_bucket = TokenBucket(config.day_cap, config.day_cap / 86400, config.day_cap, time.time())
        self.sliding_window: deque[float] = deque()
        self.backoff_until = 0.0
        self.consecutive_failures = 0

        self.restore()

    def _update_sliding_window(self):
        now = time.time()
        while self.sliding_window and now - self.sliding_window[0] > self.config.burst_window_s:
            self.sliding_window.popleft()

    def _next_wait(self) -> float:
        now = time.time()
        backoff_wait = max(0, self.backoff_until - now)
        spacing_wait = max(0, self.last_request_at + self.config.min_spacing_s - now)
        hour_wait = self.hour_bucket.wait_time()
        day_wait = self.day_bucket.wait_time()
        self._update_sliding_window()
        burst_wait = 0.0
        if len(self.sliding_window) >= self.config.burst_cap:
            burst_wait = max(0, self.sliding_window[0] + self.config.burst_window_s - now)
        return max(backoff_wait, spacing_wait, hour_wait, day_wait, burst_wait)

    def next_available_in(self) -> float:
        return self._next_wait()

    async def acquire(self, max_wait_s: float | None = None):
        """Block until a request slot is available.

        Raises RuntimeError immediately if the required wait exceeds max_wait_s.
        """
        if max_wait_s is not None and self._next_wait() > max_wait_s:
            raise RuntimeError(f"Rate limit would require waiting {self._next_wait():.1f}s (cap {max_wait_s}s)")

        while True:
            wait_time = self._next_wait()
            if wait_time > 0:
                if max_wait_s is not None and wait_time > max_wait_s:
                    raise RuntimeError(f"Rate limit would require waiting {wait_time:.1f}s (cap {max_wait_s}s)")
                await asyncio.sleep(wait_time)
                continue

            # Consume from both buckets — refund the hour token if day was exhausted
            hour_ok = self.hour_bucket.consume()
            day_ok = self.day_bucket.consume()
            if hour_ok and day_ok:
                self.last_request_at = time.time()
                self.sliding_window.append(self.last_request_at)
                self.persist()
                return
            if hour_ok and not day_ok:
                self.hour_bucket.refund()
            await asyncio.sleep(0.5)

    def record_success(self):
        self.consecutive_failures = 0
        self.backoff_until = 0.0

    def record_failure(self, kind: str = "unknown"):
        waf_kinds = {"WAF_CHALLENGE", "CAPTCHA", "RATE_LIMITED"}
        if kind in waf_kinds:
            self.consecutive_failures += 1
        else:
            self.consecutive_failures += 1
        # Exponential backoff: 30s, 60s, 120s, ... up to 1h
        delay = min(3600, 30 * (2 ** (self.consecutive_failures - 1)))
        self.backoff_until = time.time() + delay

    def stats(self) -> dict:
        self._update_sliding_window()
        return {
            "hour_remaining": int(self.hour_bucket.tokens),
            "day_remaining": int(self.day_bucket.tokens),
            "burst_usage": f"{len(self.sliding_window)}/{self.config.burst_cap}",
            "backoff": max(0, self.backoff_until - time.time())
        }

    def persist(self):
        if not self.state_path:
            return
        state = {
            "last_request_at": self.last_request_at,
            "hour_tokens": self.hour_bucket.tokens,
            "hour_last_update": self.hour_bucket.last_update,
            "day_tokens": self.day_bucket.tokens,
            "day_last_update": self.day_bucket.last_update,
            "sliding_window": list(self.sliding_window),
            "consecutive_failures": self.consecutive_failures,
            "backoff_until": self.backoff_until
        }
        temp_path = self.state_path.with_suffix(".tmp")
        # Write with owner-only permissions
        fd = os.open(str(temp_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(state))
        temp_path.rename(self.state_path)

    def restore(self):
        if not self.state_path or not self.state_path.exists():
            return
        try:
            state = json.loads(self.state_path.read_text())
            self.last_request_at = state.get("last_request_at", 0.0)
            self.hour_bucket.tokens = state.get("hour_tokens", self.config.hour_cap)
            self.hour_bucket.last_update = state.get("hour_last_update", time.time())
            self.day_bucket.tokens = state.get("day_tokens", self.config.day_cap)
            self.day_bucket.last_update = state.get("day_last_update", time.time())
            self.sliding_window = deque(state.get("sliding_window", []))
            self.consecutive_failures = state.get("consecutive_failures", 0)
            self.backoff_until = state.get("backoff_until", 0.0)
        except Exception:
            pass  # Ignore corrupt state, start fresh
