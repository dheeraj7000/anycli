"""You.com AI Chat provider — you.com

Free AI chat with search integration.
"""
import asyncio

from anyapi.providers.base import ChatProvider, ProviderConfig


class YouProvider(ChatProvider):
    PROVIDER_NAME = "you"
    URL = "https://you.com/search?fromSearchBar=true&tbm=youchat"
    NEEDS_COOKIES = False
    NEEDS_LOCALSTORAGE = False
    NEEDS_LOGIN = False

    # DOM selectors
    TEXTAREA_SELECTOR = "textarea[placeholder*='Ask'], input[placeholder*='Ask'], textarea#search-input-textarea"
    RESPONSE_SELECTOR = "div[data-testid='youchat-answer'], div.youchat-answer, div[class*='chat-answer']"
    NEW_CHAT_SELECTOR = "button:has-text('New chat'), a[href*='youchat']"

    # No auth required
    SIGN_IN_INDICATORS = []
    CAPTCHA_SELECTORS = [
        "iframe[src*='challenges.cloudflare.com']",
    ]
    WAF_MARKERS = ["Just a moment"]

    STABLE_THRESHOLD = 3.0
    STALL_TIMEOUT = 45.0
    MAX_TIMEOUT = 120.0
    BUBBLE_WAIT = 30.0

    async def _dismiss_onboarding(self):
        """You.com may show consent/onboarding."""
        await asyncio.sleep(1.0)

        dismiss = self.page.locator(
            "button:has-text('Accept'), "
            "button:has-text('Got it'), "
            "button:has-text('Continue')"
        )
        try:
            if await dismiss.count() > 0:
                await dismiss.first.click()
                await asyncio.sleep(0.5)
        except Exception:
            pass

    async def _submit_prompt(self):
        """You.com: Enter to submit."""
        textarea = self.page.locator(self.TEXTAREA_SELECTOR).first
        await textarea.press("Enter")
