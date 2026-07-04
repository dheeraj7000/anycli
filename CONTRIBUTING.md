# Contributing to AnyCLI

Thanks for your interest in contributing!

## Dev Setup

1. **Fork** the repo on GitHub (click Fork → create your own copy).
2. Clone your fork:

```bash
git clone https://github.com/<your-username>/anycli
cd anycli
git remote add upstream https://github.com/dheeraj7000/anycli
pip install -e ".[dev]"
playwright install chromium
```

## Running Tests

Pure-function tests (no daemon required):
```bash
python -m pytest tests/ -k "not e2e"
```

End-to-end tests (requires a running daemon):
```bash
anycli-daemon --provider duckduckgo &
ANYCLI_E2E=1 python -m pytest tests/ -k e2e
```

## Adding a New Provider

1. Create `anycli/providers/<name>.py` — subclass `ChatProvider`:

```python
from anycli.providers.base import ChatProvider, ProviderConfig

class MyProvider(ChatProvider):
    PROVIDER_NAME = "myprovider"
    URL = "https://example.com/chat"
    NEEDS_COOKIES = False
    NEEDS_LOCALSTORAGE = False
    NEEDS_LOGIN = False

    # Required: CSS selector for AI response containers
    RESPONSE_SELECTOR = "div.response-text"

    # Required: CSS selector for the chat input
    TEXTAREA_SELECTOR = "textarea#chat-input"

    # Optional: selector for the "New Chat" button
    NEW_CHAT_SELECTOR = "button[aria-label='New chat']"

    # Optional: URL fragments that indicate a sign-out redirect
    SIGN_IN_INDICATORS = ["/login", "/signin"]

    # Optional: selectors for Cloudflare/WAF challenges
    CAPTCHA_SELECTORS = ["iframe[src*='challenges.cloudflare.com']"]
    WAF_MARKERS = ["Just a moment"]

    # Override to dismiss provider-specific first-run dialogs
    async def _dismiss_onboarding(self):
        pass

    # Override if Enter doesn't submit (e.g. need to click a Send button)
    async def _submit_prompt(self):
        textarea = self.page.locator(self.TEXTAREA_SELECTOR).first
        await textarea.press("Enter")
```

2. Register it in `anycli/providers/registry.py` (add to the `PROVIDERS` dict and `PROVIDERS` list).

3. Test it:
```bash
anycli-daemon --provider myprovider --headed   # watch the browser
anycli --provider myprovider
› /health
› Hello!
```

## Selector Tips

- Use `--headed` mode so you can see the browser and inspect elements.
- CSS selectors are more stable than XPath; attribute selectors (`[aria-label=...]`) are more stable than class names.
- The `RESPONSE_SELECTOR` must match **each individual response bubble**, not the whole chat container, since AnyCLI counts bubbles to detect new responses.
- Add `STABLE_THRESHOLD`, `STALL_TIMEOUT`, and `MAX_TIMEOUT` class attributes if the provider is noticeably faster or slower than the defaults.

## Project Structure

```
anycli/
  cli/          # REPL, one-shot client, slash commands, streaming renderer
  daemon/       # Server, browser lifecycle, rate limiter, conversation state
  providers/    # One file per AI provider
  shared/       # JSON-RPC protocol types, error definitions
```

## PR Guidelines

- Keep PRs focused — one provider or one bug fix per PR.
- Include a brief description of the provider's auth requirements and any selector quirks.
- If selectors are fragile or known to break, add a comment explaining what they match.
