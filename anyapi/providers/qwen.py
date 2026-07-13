"""Qwen provider — chat.qwen.ai (Alibaba)

Very similar to DeepSeek in architecture. Free web chat.
"""
from anyapi.providers.base import ChatProvider, ProviderConfig


class QwenProvider(ChatProvider):
    PROVIDER_NAME = "qwen"
    URL = "https://chat.qwen.ai"
    NEEDS_COOKIES = True
    NEEDS_LOCALSTORAGE = True

    # DOM selectors
    TEXTAREA_SELECTOR = "textarea, div[contenteditable='true'][role='textbox']"
    RESPONSE_SELECTOR = "div.markdown-body, div[class*='message-content'], div[class*='assistant-message']"
    NEW_CHAT_SELECTOR = "button:has-text('New Chat'), div[class*='new-chat']"

    # Auth detection
    SIGN_IN_INDICATORS = ["/sign-in", "/login", "passport.aliyun"]
    CAPTCHA_SELECTORS = [
        "iframe[src*='captcha']",
        "div[class*='captcha']",
    ]
    WAF_MARKERS = []

    STABLE_THRESHOLD = 2.0
    STALL_TIMEOUT = 45.0
    MAX_TIMEOUT = 180.0

    async def _submit_prompt(self):
        """Qwen: Enter to send (similar to DeepSeek)."""
        textarea = self.page.locator(self.TEXTAREA_SELECTOR).first
        await textarea.press("Enter")
