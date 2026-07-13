"""Microsoft Copilot provider — copilot.microsoft.com"""
import asyncio

from anyapi.providers.base import ChatProvider, ProviderConfig


class CopilotProvider(ChatProvider):
    PROVIDER_NAME = "copilot"
    URL = "https://copilot.microsoft.com"
    NEEDS_COOKIES = True
    NEEDS_LOCALSTORAGE = False
    NEEDS_LOGIN = False  # Works without login (limited mode)

    # DOM selectors
    TEXTAREA_SELECTOR = "textarea#userInput, textarea[placeholder*='message'], #searchbox textarea"
    RESPONSE_SELECTOR = "div.ac-textBlock, div[data-content='ai-message'], .response-message-group .text-message-content"
    NEW_CHAT_SELECTOR = "button[aria-label='New topic'], button:has-text('New topic')"

    # Auth detection
    SIGN_IN_INDICATORS = ["login.microsoftonline.com", "login.live.com"]
    CAPTCHA_SELECTORS = [
        "iframe[src*='challenges.cloudflare.com']",
    ]
    WAF_MARKERS = ["Just a moment", "Checking your browser"]

    STABLE_THRESHOLD = 3.0
    STALL_TIMEOUT = 60.0
    MAX_TIMEOUT = 180.0
    BUBBLE_WAIT = 45.0

    async def _dismiss_onboarding(self):
        """Copilot may show welcome/onboarding modals."""
        await asyncio.sleep(1.5)

        dismiss_btns = self.page.locator(
            "button:has-text('Accept'), "
            "button:has-text('Got it'), "
            "button:has-text('Skip'), "
            "button[aria-label='Close']"
        )
        try:
            if await dismiss_btns.count() > 0:
                await dismiss_btns.first.click()
                await asyncio.sleep(0.5)
        except Exception:
            pass

    async def _submit_prompt(self):
        """Copilot: click send button or press Enter."""
        send_btn = self.page.locator(
            "button[aria-label='Submit'], "
            "button[aria-label='Send'], "
            "button.submit-button"
        )
        if await send_btn.count() > 0:
            await send_btn.first.click()
        else:
            textarea = self.page.locator(self.TEXTAREA_SELECTOR).first
            await textarea.press("Enter")
