"""HuggingChat provider — huggingface.co/chat

Free, open-source models. Optional login (anonymous sessions available).
"""
import asyncio

from anycli.providers.base import ChatProvider, ProviderConfig


class HuggingChatProvider(ChatProvider):
    PROVIDER_NAME = "huggingchat"
    URL = "https://huggingface.co/chat"
    NEEDS_COOKIES = True  # Optional but extends session
    NEEDS_LOCALSTORAGE = False
    NEEDS_LOGIN = False  # Works without login (limited)

    # DOM selectors
    TEXTAREA_SELECTOR = "textarea[placeholder*='message'], textarea[enterkeyhint='send']"
    RESPONSE_SELECTOR = "div.prose.dark\\:prose-invert, div[data-message-role='assistant'] .prose, .chat-message.assistant .message-body"
    NEW_CHAT_SELECTOR = "a[href='/chat'], button:has-text('New Chat')"

    # Auth detection
    SIGN_IN_INDICATORS = ["/login"]
    CAPTCHA_SELECTORS = []
    WAF_MARKERS = []

    STABLE_THRESHOLD = 2.5
    STALL_TIMEOUT = 45.0
    MAX_TIMEOUT = 180.0

    async def _dismiss_onboarding(self):
        """HuggingChat may show a disclaimer/model picker on first visit."""
        await asyncio.sleep(1.0)

        accept_btn = self.page.locator(
            "button:has-text('Accept'), "
            "button:has-text('Continue'), "
            "button:has-text('Start chatting')"
        )
        try:
            if await accept_btn.count() > 0:
                await accept_btn.first.click()
                await asyncio.sleep(1.0)
        except Exception:
            pass

    async def _submit_prompt(self):
        """HuggingChat: Enter to send."""
        textarea = self.page.locator(self.TEXTAREA_SELECTOR).first
        await textarea.press("Enter")
