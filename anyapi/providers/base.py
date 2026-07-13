"""Abstract base class for all chat providers."""
import asyncio
import json
import logging
import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterator, Optional

from playwright.async_api import (
    async_playwright,
    BrowserContext,
    Page,
    Playwright,
    TimeoutError as PWTimeout,
)

from anyapi.shared.errors import (
    DaemonError,
    CAPTCHA,
    NETWORK,
    SELECTOR_BROKEN,
    SESSION_EXPIRED,
    TIMEOUT,
    WAF_CHALLENGE,
)

logger = logging.getLogger(__name__)


@dataclass
class ProviderConfig:
    """Configuration for a provider instance."""
    name: str
    url: str
    cookies_path: Optional[Path] = None
    localstorage_path: Optional[Path] = None
    headless: bool = True
    user_data_dir: Optional[Path] = None
    debug_dir: Optional[Path] = None
    # Auth requirements
    needs_cookies: bool = True
    needs_localstorage: bool = False
    needs_login: bool = True  # False for no-login providers like DuckDuckGo


class ChatProvider(ABC):
    """Abstract base for browser-automated chat providers.

    Subclasses define the DOM selectors, auth requirements, and any
    provider-specific quirks. The lifecycle (start/send/new_chat/close)
    is shared.
    """

    # Subclasses must set these
    PROVIDER_NAME: str = ""
    URL: str = ""
    NEEDS_COOKIES: bool = True
    NEEDS_LOCALSTORAGE: bool = False
    NEEDS_LOGIN: bool = True

    # DOM selectors — subclasses must override RESPONSE_SELECTOR
    TEXTAREA_SELECTOR: str = "textarea"
    RESPONSE_SELECTOR: str = ""
    SIGN_IN_INDICATORS: list[str] = []
    CAPTCHA_SELECTORS: list[str] = []
    WAF_MARKERS: list[str] = []
    NEW_CHAT_SELECTOR: str = ""

    # Timing
    POLL_INTERVAL: float = 0.2
    STABLE_THRESHOLD: float = 2.0  # seconds with no new content = done
    STALL_TIMEOUT: float = 45.0
    MAX_TIMEOUT: float = 180.0
    BUBBLE_WAIT: float = 30.0

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        # Skip validation for abstract intermediate classes
        if not getattr(cls, "__abstractmethods__", None) and not cls.RESPONSE_SELECTOR:
            raise TypeError(
                f"{cls.__name__} must define a non-empty RESPONSE_SELECTOR class attribute"
            )

    def __init__(self, config: ProviderConfig):
        self.config = config
        self.headless = config.headless

        # Use provider's dedicated debug directory, never /tmp
        if config.debug_dir:
            self.debug_dir = config.debug_dir
        else:
            self.debug_dir = Path.home() / ".local" / "share" / "anyapi" / "debug"
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        try:
            self.debug_dir.chmod(0o700)
        except Exception:
            pass

        self.playwright: Optional[Playwright] = None
        self.browser = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self._lock = asyncio.Lock()
        self._localstorage_injected: bool = False

    # ─── Auth ───────────────────────────────────────────────────────────

    def load_cookies(self) -> list[dict]:
        """Load and normalize cookies from file."""
        if not self.config.cookies_path or not self.config.cookies_path.exists():
            return []
        raw = json.loads(self.config.cookies_path.read_text())
        return self._normalize_cookies(raw)

    def _normalize_cookies(self, raw: list[dict]) -> list[dict]:
        """Convert Cookie-Editor JSON export → Playwright cookie format."""
        out = []
        for c in raw:
            cookie = {
                "name": c["name"],
                "value": c["value"],
                "domain": c.get("domain", ""),
                "path": c.get("path", "/"),
                "httpOnly": c.get("httpOnly", False),
                "secure": c.get("secure", True),
            }
            ss = (c.get("sameSite") or "").lower()
            if ss in ("no_restriction", "none"):
                cookie["sameSite"] = "None"
            elif ss == "strict":
                cookie["sameSite"] = "Strict"
            elif ss == "lax":
                cookie["sameSite"] = "Lax"
            if "expirationDate" in c:
                cookie["expires"] = int(c["expirationDate"])
            elif "expires" in c and isinstance(c["expires"], (int, float)):
                cookie["expires"] = int(c["expires"])
            if cookie.get("sameSite") == "None":
                cookie["secure"] = True
            out.append(cookie)
        return out

    def load_localstorage(self) -> dict[str, str]:
        """Load localStorage entries to inject before navigation."""
        if not self.config.localstorage_path or not self.config.localstorage_path.exists():
            return {}
        return json.loads(self.config.localstorage_path.read_text())

    # ─── Lifecycle ──────────────────────────────────────────────────────

    async def start(self):
        """Launch browser, inject auth, navigate to chat."""
        logger.info(f"[{self.PROVIDER_NAME}] Starting Playwright...")
        self.playwright = await async_playwright().start()

        # Only disable sandbox when explicitly requested (e.g. Docker without user namespaces)
        launch_args = []
        if os.environ.get("ANYCLI_NO_SANDBOX"):
            launch_args.append("--no-sandbox")

        viewport = {"width": 1280, "height": 800}
        ua = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        )

        if self.config.user_data_dir:
            self.context = await self.playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.config.user_data_dir),
                headless=self.headless,
                args=launch_args,
                viewport=viewport,
                user_agent=ua,
            )
        else:
            self.browser = await self.playwright.chromium.launch(
                headless=self.headless, args=launch_args
            )
            self.context = await self.browser.new_context(
                viewport=viewport, user_agent=ua
            )

        await self._inject_auth()

        self.page = await self.context.new_page()
        logger.info(f"[{self.PROVIDER_NAME}] Navigating to {self.config.url}...")
        try:
            await self.page.goto(self.config.url, wait_until="domcontentloaded", timeout=30_000)
        except PWTimeout as e:
            raise DaemonError(NETWORK, f"Navigation to {self.config.url} timed out") from e

        await self._post_nav_checks()
        logger.info(f"[{self.PROVIDER_NAME}] Ready.")

    async def _inject_auth(self):
        """Inject cookies and localStorage into the browser context."""
        if self.NEEDS_COOKIES:
            cookies = self.load_cookies()
            if cookies:
                await self.context.add_cookies(cookies)

        if self.NEEDS_LOCALSTORAGE:
            ls = self.load_localstorage()
            if ls:
                if not self._localstorage_injected:
                    # First injection: register as init script (runs on every page load)
                    init = "; ".join(
                        f"localStorage.setItem({json.dumps(k)}, {json.dumps(v)})"
                        for k, v in ls.items()
                    )
                    await self.context.add_init_script(init)
                    self._localstorage_injected = True
                else:
                    # Subsequent reload: apply directly to the live page
                    for k, v in ls.items():
                        try:
                            await self.page.evaluate(
                                f"localStorage.setItem({json.dumps(k)}, {json.dumps(v)})"
                            )
                        except Exception as e:
                            logger.warning(f"[{self.PROVIDER_NAME}] localStorage inject failed for {k!r}: {e}")

    async def _post_nav_checks(self):
        """Check for WAF, captcha, sign-in redirect; run provider onboarding hook."""
        await asyncio.sleep(0.5)  # SPA hydration

        # Sign-in redirect
        if self._is_signed_out():
            raise DaemonError(
                SESSION_EXPIRED,
                f"[{self.PROVIDER_NAME}] Session expired — re-export credentials."
            )

        # Captcha
        for sel in self.CAPTCHA_SELECTORS:
            if await self.page.locator(sel).count() > 0:
                await self._screenshot("captcha")
                raise DaemonError(
                    CAPTCHA,
                    f"[{self.PROVIDER_NAME}] Captcha detected. Solve manually in --headed mode."
                )

        # WAF
        if self.WAF_MARKERS:
            try:
                body_text = await self.page.locator("body").inner_text(timeout=2000)
                for marker in self.WAF_MARKERS:
                    if marker.lower() in body_text.lower():
                        await self._screenshot("waf")
                        raise DaemonError(WAF_CHALLENGE, f"[{self.PROVIDER_NAME}] WAF challenge: {marker!r}")
            except PWTimeout:
                pass

        # Provider-specific onboarding: dismiss modals, accept terms, etc.
        await self._dismiss_onboarding()

        # Composer must be visible
        await self._wait_for_composer()

    async def _dismiss_onboarding(self):
        """Override in subclasses to dismiss provider-specific first-run dialogs."""
        pass

    def _is_signed_out(self) -> bool:
        """Check if the page indicates a signed-out state."""
        url = self.page.url
        for indicator in self.SIGN_IN_INDICATORS:
            if indicator in url:
                return True
        return False

    async def _wait_for_composer(self, timeout_ms: int = 20_000):
        """Wait for the chat input textarea to be visible."""
        try:
            await self.page.locator(self.TEXTAREA_SELECTOR).first.wait_for(
                state="visible", timeout=timeout_ms
            )
        except PWTimeout:
            if self._is_signed_out():
                raise DaemonError(SESSION_EXPIRED, f"[{self.PROVIDER_NAME}] Session expired.")
            path = await self._screenshot("selector_broken_textarea")
            raise DaemonError(
                SELECTOR_BROKEN,
                f"[{self.PROVIDER_NAME}] Composer ({self.TEXTAREA_SELECTOR!r}) not visible.",
                debug_path=str(path),
            )

    async def _screenshot(self, label: str) -> Path:
        ts = int(time.time())
        path = self.debug_dir / f"{ts}-{self.PROVIDER_NAME}-{label}.png"
        try:
            await self.page.screenshot(path=str(path), full_page=True)
        except Exception as e:
            logger.warning(f"Screenshot failed: {e}")
        return path

    # ─── Chat operations ────────────────────────────────────────────────

    async def ensure_chat_loaded(self):
        """Verify the chat UI is ready."""
        try:
            await self.page.locator(self.TEXTAREA_SELECTOR).first.wait_for(
                state="visible", timeout=30_000
            )
        except PWTimeout:
            if self._is_signed_out():
                raise DaemonError(SESSION_EXPIRED, f"[{self.PROVIDER_NAME}] Session expired mid-use.")
            path = await self._screenshot("selector_broken_textarea")
            raise DaemonError(
                SELECTOR_BROKEN,
                f"[{self.PROVIDER_NAME}] Composer not visible.",
                debug_path=str(path),
            )

    async def new_chat(self):
        """Start a new conversation in the browser."""
        async with self._lock:
            if self.NEW_CHAT_SELECTOR:
                try:
                    btn = self.page.locator(self.NEW_CHAT_SELECTOR).first
                    if await btn.count() > 0:
                        await btn.click()
                        await asyncio.sleep(1)
                        await self._wait_for_composer()
                        return
                except Exception:
                    pass
            # Fallback: reload the page
            await self.page.goto(self.config.url, wait_until="domcontentloaded")
            await self._post_nav_checks()

    async def health_check(self) -> dict:
        """Return health status dict."""
        try:
            url = self.page.url
            signed_out = self._is_signed_out()
            composer_visible = await self.page.locator(self.TEXTAREA_SELECTOR).first.is_visible()
            return {
                "provider": self.PROVIDER_NAME,
                "url": url,
                "signed_out": signed_out,
                "composer_visible": composer_visible,
                "ok": (not signed_out) and composer_visible,
            }
        except Exception as e:
            return {"provider": self.PROVIDER_NAME, "ok": False, "error": str(e)}

    async def send(self, prompt: str, timeout_s: float = 0) -> AsyncIterator[str]:
        """Type prompt, submit, yield response text deltas."""
        timeout_s = timeout_s or self.MAX_TIMEOUT
        async with self._lock:
            await self.ensure_chat_loaded()

            await self._type_prompt(prompt)

            before_count = await self.page.locator(self.RESPONSE_SELECTOR).count()

            await self._submit_prompt()

            # Wait for a new response bubble to appear
            start = time.time()
            while time.time() - start < self.BUBBLE_WAIT:
                count = await self.page.locator(self.RESPONSE_SELECTOR).count()
                if count > before_count:
                    break
                if self._is_signed_out():
                    raise DaemonError(SESSION_EXPIRED, f"[{self.PROVIDER_NAME}] Session expired while sending.")
                await asyncio.sleep(0.3)
            else:
                path = await self._screenshot("no_bubble")
                raise DaemonError(
                    SELECTOR_BROKEN,
                    f"[{self.PROVIDER_NAME}] No response bubble appeared within {self.BUBBLE_WAIT}s.",
                    debug_path=str(path),
                )

            reply = self.page.locator(self.RESPONSE_SELECTOR).nth(before_count)
            last_len = 0
            stable_since: float | None = None
            last_growth_at = time.time()

            while time.time() - start < timeout_s:
                try:
                    text = await reply.inner_text()
                except Exception:
                    text = ""

                if text:
                    if len(text) > last_len:
                        delta = text[last_len:]
                        yield delta
                        last_len = len(text)
                        stable_since = None
                        last_growth_at = time.time()
                    elif len(text) == last_len and last_len > 0:
                        if stable_since is None:
                            stable_since = time.time()
                        elif time.time() - stable_since >= self.STABLE_THRESHOLD:
                            return

                # Stall watchdog: no new content for too long
                if last_len > 0 and (time.time() - last_growth_at) > self.STALL_TIMEOUT:
                    raise DaemonError(TIMEOUT, f"[{self.PROVIDER_NAME}] Response stalled for {self.STALL_TIMEOUT}s.")

                await asyncio.sleep(self.POLL_INTERVAL)

            raise DaemonError(TIMEOUT, f"[{self.PROVIDER_NAME}] Response did not complete within {timeout_s}s.")

    async def _type_prompt(self, prompt: str):
        """Type into the composer. Override for non-standard input elements."""
        textarea = self.page.locator(self.TEXTAREA_SELECTOR).first
        await textarea.click()
        await textarea.fill(prompt)

    async def _submit_prompt(self):
        """Submit the prompt. Default: press Enter. Override if needed."""
        textarea = self.page.locator(self.TEXTAREA_SELECTOR).first
        await textarea.press("Enter")

    async def close(self):
        """Shut down browser resources."""
        try:
            if self.context:
                await self.context.close()
            if self.browser:
                await self.browser.close()
            if self.playwright:
                await self.playwright.stop()
        except Exception as e:
            logger.warning(f"[{self.PROVIDER_NAME}] Error during close: {e}")
