"""
Simple DeepSeek chat automation via Playwright (cookie-based, headless).

Setup (one time):
  1. In your Windows Chrome/Edge, install the "Cookie-Editor" extension:
       https://cookie-editor.com/  (or search the Chrome/Edge web store)
  2. Visit https://chat.deepseek.com  (you should be logged in already)
  3. Click the Cookie-Editor icon, then "Export" -> "Export as JSON"
     (it copies the JSON to your clipboard)
  4. Save the JSON into a file at:
       /root/myai/deepseek_cookies.json
     e.g. open it in nano and paste, or write from PowerShell:
       wsl.exe -e bash -c "cat > /root/myai/deepseek_cookies.json"
       then paste and Ctrl-D.

Usage:
  python deepseek_chat.py "What is the capital of France?"
  python deepseek_chat.py --show "Tell me a joke"     # visible browser

Install:
  pip install playwright
  playwright install chromium
"""

import argparse
import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).parent
COOKIES_FILE = HERE / "deepseek_cookies.json"
LOCALSTORAGE_FILE = HERE / "deepseek_localstorage.json"
PROFILE_DIR = HERE / "deepseek_profile"
URL = "https://chat.deepseek.com"


def _normalize_cookies(raw):
    """Convert Cookie-Editor JSON export -> Playwright cookie format."""
    out = []
    for c in raw:
        cookie = {
            "name": c["name"],
            "value": c["value"],
            "domain": c.get("domain", ".deepseek.com"),
            "path": c.get("path", "/"),
            "httpOnly": c.get("httpOnly", False),
            "secure": c.get("secure", True),
        }
        # sameSite: Cookie-Editor uses "no_restriction"/"lax"/"strict"/"unspecified"
        ss = (c.get("sameSite") or "").lower()
        if ss in ("no_restriction", "none"):
            cookie["sameSite"] = "None"
        elif ss == "strict":
            cookie["sameSite"] = "Strict"
        elif ss == "lax":
            cookie["sameSite"] = "Lax"
        # expirationDate -> expires
        if "expirationDate" in c:
            cookie["expires"] = int(c["expirationDate"])
        elif "expires" in c and isinstance(c["expires"], (int, float)):
            cookie["expires"] = int(c["expires"])
        # Playwright requires sameSite=None to be paired with secure=True
        if cookie.get("sameSite") == "None":
            cookie["secure"] = True
        out.append(cookie)
    return out


def load_cookies():
    if not COOKIES_FILE.exists():
        print(
            f"No cookies file at {COOKIES_FILE}.\n"
            "Export cookies from your browser (see the docstring) and try again.",
            file=sys.stderr,
        )
        sys.exit(1)
    raw = json.loads(COOKIES_FILE.read_text())
    return _normalize_cookies(raw)


def ask(prompt: str, headless: bool = True, timeout_s: int = 120) -> str:
    cookies = load_cookies()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless, args=["--no-sandbox"])
        ctx = browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
        )
        ctx.add_cookies(cookies)

        # Inject localStorage (DeepSeek's actual auth lives in localStorage.userToken).
        if LOCALSTORAGE_FILE.exists():
            ls = json.loads(LOCALSTORAGE_FILE.read_text())
            init = "; ".join(
                f"localStorage.setItem({json.dumps(k)}, {json.dumps(v)})"
                for k, v in ls.items()
            )
            ctx.add_init_script(init)

        page = ctx.new_page()
        page.goto(URL, wait_until="domcontentloaded")

        # Wait for chat composer.
        textarea = page.locator("textarea").first
        textarea.wait_for(state="visible", timeout=30_000)
        textarea.click()
        textarea.fill(prompt)

        msg_selector = "div.ds-markdown, div[class*='markdown']"
        before = page.locator(msg_selector).count()

        textarea.press("Enter")

        # Wait for new assistant bubble.
        start = time.time()
        while time.time() - start < timeout_s:
            if page.locator(msg_selector).count() > before:
                break
            time.sleep(0.3)
        else:
            ctx.close()
            browser.close()
            raise TimeoutError("No new response bubble appeared.")

        reply = page.locator(msg_selector).nth(before)

        # Wait until response stops growing for 2s straight.
        last_len = -1
        stable_for = 0.0
        poll = 0.5
        while time.time() - start < timeout_s:
            text = reply.inner_text()
            if text and len(text) == last_len:
                stable_for += poll
                if stable_for >= 2.0:
                    break
            else:
                stable_for = 0.0
                last_len = len(text)
            time.sleep(poll)

        text = reply.inner_text()
        ctx.close()
        browser.close()
        return text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("prompt", help="Prompt to send to DeepSeek")
    ap.add_argument("--show", action="store_true", help="Visible browser (debug)")
    args = ap.parse_args()
    print(ask(args.prompt, headless=not args.show))


if __name__ == "__main__":
    main()
