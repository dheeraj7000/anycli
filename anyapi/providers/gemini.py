"""Google Gemini provider — gemini.google.com"""
import asyncio

from anyapi.providers.base import ChatProvider, ProviderConfig


class GeminiProvider(ChatProvider):
    PROVIDER_NAME = "gemini"
    URL = "https://gemini.google.com/app"
    NEEDS_COOKIES = True
    NEEDS_LOCALSTORAGE = False

    # DOM selectors
    TEXTAREA_SELECTOR = "div.ql-editor[contenteditable='true'], rich-textarea .ql-editor, div[aria-label*='prompt']"
    RESPONSE_SELECTOR = "message-content .model-response-text, .response-container .markdown, model-response .response-content"
    NEW_CHAT_SELECTOR = "button[aria-label='New chat'], a[aria-label='New chat']"

    # Auth detection
    SIGN_IN_INDICATORS = ["accounts.google.com/signin", "accounts.google.com/v3"]
    CAPTCHA_SELECTORS = [
        "iframe[src*='recaptcha']",
        "iframe[src*='challenges.google.com']",
    ]
    WAF_MARKERS = []

    # Gemini can be slow for complex queries
    STABLE_THRESHOLD = 3.0
    STALL_TIMEOUT = 60.0
    MAX_TIMEOUT = 240.0
    BUBBLE_WAIT = 45.0

    async def _type_prompt(self, prompt: str):
        """Gemini uses a Quill-based rich text editor."""
        el = self.page.locator(self.TEXTAREA_SELECTOR).first
        await el.click()
        # Quill editor — use insertText via execCommand
        await self.page.evaluate(
            """(text) => {
                const editor = document.querySelector('.ql-editor[contenteditable]') ||
                               document.querySelector('div[aria-label*="prompt"]');
                if (editor) {
                    editor.focus();
                    document.execCommand('selectAll', false, null);
                    document.execCommand('insertText', false, text);
                }
            }""",
            prompt,
        )

    async def _submit_prompt(self):
        """Gemini: click the send button."""
        send_btn = self.page.locator(
            "button[aria-label='Send message'], "
            "button.send-button, "
            "button[mattooltip='Send message']"
        )
        # Wait briefly for button to become enabled
        await asyncio.sleep(0.3)
        if await send_btn.count() > 0:
            await send_btn.first.click()
        else:
            # Fallback: Enter key
            el = self.page.locator(self.TEXTAREA_SELECTOR).first
            await el.press("Enter")
