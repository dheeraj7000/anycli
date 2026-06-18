"""DuckDuckGo AI Chat provider — duckduckgo.com/aichat

No login required. Simplest provider to automate.
"""
import asyncio

from anycli.providers.base import ChatProvider, ProviderConfig


class DuckDuckGoProvider(ChatProvider):
    PROVIDER_NAME = "duckduckgo"
    URL = "https://duckduckgo.com/aichat"
    NEEDS_COOKIES = False
    NEEDS_LOCALSTORAGE = False
    NEEDS_LOGIN = False

    # DOM selectors
    TEXTAREA_SELECTOR = "textarea[placeholder*='message'], textarea.js-chat-input, textarea"
    RESPONSE_SELECTOR = "div.js-chat-response, div[data-testid='chat-response'], div.chat-message--assistant .message-text"
    NEW_CHAT_SELECTOR = "button.js-new-chat, button[aria-label='New chat']"

    # No real auth, but may show terms acceptance
    SIGN_IN_INDICATORS = []
    CAPTCHA_SELECTORS = []
    WAF_MARKERS = []

    # DuckDuckGo is usually fast
    STABLE_THRESHOLD = 2.0
    STALL_TIMEOUT = 30.0
    MAX_TIMEOUT = 120.0

    async def _dismiss_onboarding(self):
        """DuckDuckGo may show a terms/disclaimer modal on first visit."""
        await asyncio.sleep(1.0)

        accept_btn = self.page.locator(
            "button:has-text('Get Started'), "
            "button:has-text('I Agree'), "
            "button:has-text('Start'), "
            "button:has-text('Continue')"
        )
        try:
            if await accept_btn.count() > 0:
                await accept_btn.first.click()
                await asyncio.sleep(1.0)
        except Exception:
            pass

    async def _submit_prompt(self):
        """DuckDuckGo: Enter to send."""
        textarea = self.page.locator(self.TEXTAREA_SELECTOR).first
        await textarea.press("Enter")
