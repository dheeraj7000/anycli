"""ChatGPT provider — chatgpt.com"""
import asyncio

from anyapi.providers.base import ChatProvider, ProviderConfig


class ChatGPTProvider(ChatProvider):
    PROVIDER_NAME = "chatgpt"
    URL = "https://chatgpt.com"
    NEEDS_COOKIES = True
    NEEDS_LOCALSTORAGE = False

    # DOM selectors (ChatGPT uses a contenteditable div as input)
    TEXTAREA_SELECTOR = "#prompt-textarea, div[id='prompt-textarea']"
    RESPONSE_SELECTOR = "div[data-message-author-role='assistant']"
    NEW_CHAT_SELECTOR = "a[href='/']"

    # Auth detection
    SIGN_IN_INDICATORS = ["/auth/login", "auth0.openai.com", "/login"]
    CAPTCHA_SELECTORS = [
        "iframe[src*='challenges.cloudflare.com']",
        "#cf-turnstile",
    ]
    WAF_MARKERS = ["Verify you are human", "Just a moment"]

    # ChatGPT streams can be slower to stabilize
    STABLE_THRESHOLD = 3.0
    STALL_TIMEOUT = 60.0
    MAX_TIMEOUT = 240.0

    async def _type_prompt(self, prompt: str):
        """ChatGPT uses a contenteditable ProseMirror div, not a plain textarea."""
        el = self.page.locator(self.TEXTAREA_SELECTOR).first
        await el.click()
        # ProseMirror doesn't respond well to fill(); use keyboard typing for short prompts
        # For longer prompts, use clipboard paste
        if len(prompt) > 200:
            await self.page.evaluate(
                """(text) => {
                    const el = document.querySelector('#prompt-textarea');
                    if (el) {
                        el.focus();
                        document.execCommand('insertText', false, text);
                    }
                }""",
                prompt,
            )
        else:
            await el.fill(prompt)

    async def _submit_prompt(self):
        """ChatGPT: click the send button (Enter sometimes doesn't work with ProseMirror)."""
        # Try send button first
        send_btn = self.page.locator("button[data-testid='send-button'], button[aria-label='Send prompt']")
        if await send_btn.count() > 0:
            await send_btn.first.click()
        else:
            # Fallback to Enter
            textarea = self.page.locator(self.TEXTAREA_SELECTOR).first
            await textarea.press("Enter")
