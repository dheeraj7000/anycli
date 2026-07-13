"""DeepSeek provider — chat.deepseek.com"""
from anyapi.providers.base import ChatProvider, ProviderConfig


class DeepSeekProvider(ChatProvider):
    PROVIDER_NAME = "deepseek"
    URL = "https://chat.deepseek.com"
    NEEDS_COOKIES = True
    NEEDS_LOCALSTORAGE = True

    # DOM selectors
    TEXTAREA_SELECTOR = "textarea"
    RESPONSE_SELECTOR = "div.ds-markdown, div[class*='markdown']"
    NEW_CHAT_SELECTOR = "text=New Chat"

    # Auth detection
    SIGN_IN_INDICATORS = ["/sign_in"]
    CAPTCHA_SELECTORS = [
        "iframe[src*='hcaptcha']",
        "iframe[src*='captcha']",
        "[data-hcaptcha-widget-id]",
    ]
    WAF_MARKERS = ["Request blocked", "AWS WAF", "you have been blocked"]

    # Timing (DeepSeek is relatively fast)
    STABLE_THRESHOLD = 2.0
    STALL_TIMEOUT = 45.0
