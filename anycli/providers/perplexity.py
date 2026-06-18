"""Perplexity AI provider — perplexity.ai

Free tier with search-augmented answers.
"""
import asyncio

from anycli.providers.base import ChatProvider, ProviderConfig


class PerplexityProvider(ChatProvider):
    PROVIDER_NAME = "perplexity"
    URL = "https://www.perplexity.ai"
    NEEDS_COOKIES = True
    NEEDS_LOCALSTORAGE = False
    NEEDS_LOGIN = False  # Works without login (limited queries per day)

    # DOM selectors
    TEXTAREA_SELECTOR = "textarea[placeholder*='Ask'], textarea[placeholder*='ask'], textarea"
    RESPONSE_SELECTOR = "div.prose, div[class*='answer-text'], div.markdown-content"
    NEW_CHAT_SELECTOR = "a[href='/'], button:has-text('New Thread')"

    # Auth detection (sign-in is optional)
    SIGN_IN_INDICATORS = []  # No forced redirect
    CAPTCHA_SELECTORS = [
        "iframe[src*='challenges.cloudflare.com']",
    ]
    WAF_MARKERS = ["Just a moment", "Checking your browser"]

    # Perplexity does a search step before answering
    STABLE_THRESHOLD = 3.0
    STALL_TIMEOUT = 60.0
    MAX_TIMEOUT = 120.0
    BUBBLE_WAIT = 45.0

    async def _dismiss_onboarding(self):
        """Perplexity may show a cookie/signup modal."""
        await asyncio.sleep(1.5)

        dismiss = self.page.locator(
            "button:has-text('Got it'), "
            "button:has-text('Close'), "
            "button[aria-label='Close']"
        )
        try:
            if await dismiss.count() > 0:
                await dismiss.first.click()
                await asyncio.sleep(0.5)
        except Exception:
            pass

    async def _submit_prompt(self):
        """Perplexity: Enter to submit or click send button."""
        send_btn = self.page.locator(
            "button[aria-label='Submit'], "
            "button[aria-label='Search'], "
            "button.bg-super"
        )
        if await send_btn.count() > 0:
            await send_btn.first.click()
        else:
            textarea = self.page.locator(self.TEXTAREA_SELECTOR).first
            await textarea.press("Enter")
