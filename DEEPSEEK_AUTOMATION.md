# DeepSeek Web Chat Automation — Technical Reference

This document captures what works (and what we learned the hard way) for
driving `https://chat.deepseek.com` via Playwright. The CLI plan in
[`CLI_PLAN.md`](./CLI_PLAN.md) builds on this.

---

## 1. What works

A headless Chromium session that:

1. Loads cookies from `deepseek_cookies.json`.
2. Injects `localStorage.userToken` (the real auth) via `add_init_script` before page navigation.
3. Navigates to `https://chat.deepseek.com`.
4. Types into the first `<textarea>`, presses Enter.
5. Waits for a new assistant bubble (`div.ds-markdown`) and reads `inner_text()` once it stops growing for 2s.

Reference implementation: `deepseek_chat.py` in this folder.

---

## 2. The auth trick (this is the critical insight)

DeepSeek's web auth is **not** purely cookie-based. The browser actually checks
`localStorage.userToken` on every page load. Without it, the SPA redirects to
`/sign_in` even with valid cookies.

| Source             | What it provides                                                                                  |
| ------------------ | ------------------------------------------------------------------------------------------------- |
| Cookies            | `aws-waf-token` (WAF challenge), `ds_session_id` (HttpOnly session ID), `intercom-device-id-*`    |
| **localStorage**   | `userToken` (the actual bearer credential — wrapped in `{"value":"...","__version":"0"}`)         |

### How to extract them (one-time per user)

**Cookies** — Install [Cookie-Editor](https://cookie-editor.com/) extension in
the browser where the user is logged in, visit `chat.deepseek.com`, export as
JSON.

**localStorage** — DevTools Console at `chat.deepseek.com`:
```js
copy(JSON.stringify(localStorage))
```
For our needs we only need the `userToken` key. Other keys are caches/feature
flags and are not required for auth.

### Storage format

```json
// deepseek_cookies.json (Cookie-Editor format)
[
  { "domain": ".deepseek.com", "name": "aws-waf-token", "value": "...", "sameSite": "lax", "secure": true, "expirationDate": 1780973824 },
  { "domain": "chat.deepseek.com", "name": "ds_session_id", "value": "...", "sameSite": "strict", "secure": true, "httpOnly": true, "session": true }
]
```

```json
// deepseek_localstorage.json
{
  "userToken": "{\"value\":\"<the-real-token>\",\"__version\":\"0\"}"
}
```

**Note** the `userToken` value is a JSON string containing a JSON object. The
outer string is what gets stored in `localStorage.userToken`. Do not unwrap it.

### Cookie → Playwright format mapping

Cookie-Editor's `sameSite` field → Playwright's enum:

| Cookie-Editor          | Playwright |
| ---------------------- | ---------- |
| `no_restriction`, `none` | `None`     |
| `lax`                  | `Lax`      |
| `strict`               | `Strict`   |

`expirationDate` (float) → `expires` (int). `sameSite=None` requires `secure=true`.

---

## 3. DOM selectors (current as of 2026-06)

| Element                      | Selector                                       | Notes                                                                        |
| ---------------------------- | ---------------------------------------------- | ---------------------------------------------------------------------------- |
| Prompt input                 | `textarea` (first one on the page)             | Standard `<textarea>`, not contenteditable.                                  |
| Send                         | Press Enter on the textarea                    | A send button exists but Enter is reliable.                                  |
| Assistant response container | `div.ds-markdown, div[class*='markdown']`      | One per assistant message. `nth(N)` to target the Nth.                        |
| Login redirect indicator     | URL contains `/sign_in`                        | Use this to detect dead session.                                             |

These selectors are **fragile** — DeepSeek can rename classes any deploy. A
production tool must:

- Have a single "selectors" config file that can be hot-swapped.
- Detect breakage (e.g. textarea wait timeout) and surface a clear error rather than hanging.

---

## 4. Detecting "response done"

DeepSeek streams tokens. There's no explicit "done" signal in the DOM that's
easy to grab. The reliable heuristic:

1. Count existing `div.ds-markdown` elements before sending → `N`.
2. After sending, wait until count > `N`.
3. Read `.nth(N).inner_text()` repeatedly every 500ms.
4. When text length is unchanged for 2 consecutive seconds → done.

Edge cases:
- Empty initial text: don't treat `text=""` as stable.
- Very long generations: cap total wait at e.g. 180s.
- Network glitch mid-stream: DeepSeek auto-resumes; the heuristic handles it because the text will start growing again.

A future improvement is hooking the SSE stream directly (DeepSeek uses SSE for
the chat completion endpoint). That eliminates the polling entirely but
couples us harder to their network protocol.

---

## 5. Known constraints / threats

| Risk                                      | Signal                                              | Mitigation                                                |
| ----------------------------------------- | --------------------------------------------------- | --------------------------------------------------------- |
| AWS WAF challenge appears                 | Page loads a captcha / `aws-waf-token` invalidated  | Re-export cookies; alert user                             |
| `ds_session_id` expired                   | Redirect to `/sign_in`                              | Re-export cookies + localStorage                          |
| `userToken` rotated                       | Redirect to `/sign_in`                              | Re-export localStorage                                    |
| Captcha (hCaptcha)                        | `chat_hcaptcha` feature flag in localStorage        | Manual solve (visible browser fallback)                   |
| Selectors change                          | Textarea / markdown selector times out              | Configurable selectors, fail-fast                         |
| Rate limited / IP blocked                 | 429/403 or WAF challenge                            | Token bucket throttling + exponential backoff             |
| Quota signals from app                    | `edit_quota:5, regenerate_quota:5` per message      | Don't regenerate/edit > 5x; the CLI shouldn't expose this |

---

## 6. Performance characteristics (observed)

| Operation                           | Time      |
| ----------------------------------- | --------- |
| Cold start (launch headless Chromium + nav) | ~3–5 s    |
| Type + send                         | <500 ms   |
| Wait for first response token       | 1–3 s     |
| Generation (short reply)            | 2–6 s     |

A persistent browser context (kept alive across queries) avoids the 3–5s cold
start. This is the primary reason the CLI plan uses a daemon.

---

## 7. Refreshing credentials

A scripted "credential refresh" flow is hard because of WAF + captcha. The
realistic UX:

1. User runs `<cli> auth refresh`.
2. The CLI prints instructions for exporting cookies + localStorage.
3. User pastes the JSON into stdin or saves to a known path.
4. CLI validates by doing a dry-run `goto(URL)` and checking it does NOT redirect to `/sign_in`.

Cookies last days; the `userToken` appears stable across sessions until
explicit logout or password change.

---

## 8. File layout (current prototype)

```
/root/myai/
├── deepseek_chat.py             # Working prototype
├── deepseek_cookies.json        # Exported cookies (gitignore!)
├── deepseek_localstorage.json   # Exported localStorage (gitignore!)
├── DEEPSEEK_AUTOMATION.md       # This file
└── CLI_PLAN.md                  # Build plan for the CLI tool
```

**Both JSON files are credentials. Never commit them.**
