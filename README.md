# AnyCLI

[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Playwright](https://img.shields.io/badge/powered%20by-Playwright-45ba4b)](https://playwright.dev/)

> **Chat with ChatGPT, DeepSeek, Gemini, and 6 more AI services — straight from your terminal. No API key. No credit card. No limits.**

```
$ anycli --provider duckduckgo "Explain how transformers work in 3 sentences"

Transformers use self-attention to weigh the relevance of every word against
every other word in a sequence simultaneously — unlike RNNs which process
words one at a time. A stack of these attention layers lets the model build
rich contextual representations of language. This parallelism is why
transformers train faster and scale better than their predecessors.
```

AnyCLI drives real browser sessions behind the scenes (via Playwright), so you get the full power of each provider's free tier — right in your shell. Use it as an interactive REPL, pipe it into scripts, or inline source files for instant code review.

> **Legal notice:** This tool automates web interfaces without using official APIs. Use may violate the Terms of Service of individual providers. It is intended for **personal experimentation and research only**. You are responsible for reviewing each provider's ToS before use. The authors accept no liability.

---

## 9 Providers. 5 Need Zero Setup.

| Provider | Free to use | Setup |
|---|---|---|
| `duckduckgo` | ✅ | Nothing — just run it |
| `copilot` | ✅ | Nothing — just run it |
| `huggingchat` | ✅ | Nothing — just run it |
| `perplexity` | ✅ | Nothing — just run it |
| `you` | ✅ | Nothing — just run it |
| `deepseek` | ✅ | Export cookies + localStorage (5 min) |
| `chatgpt` | ✅ | Export cookies (5 min) |
| `gemini` | ✅ | Export cookies (5 min) |
| `qwen` | ✅ | Export cookies + localStorage (5 min) |

---

## Installation

```bash
pip install anycli
playwright install chromium   # one-time browser download (~150 MB)
```

That's it. No accounts, no tokens, no `.env` file.

> Requires Python 3.10+ on Linux or macOS (Windows: WSL2 works great).

**Install from source:**
```bash
git clone https://github.com/dheeraj7000/anycli
cd anycli
pip install -e .
playwright install chromium
```

---

## Quick Start — Zero Setup, Zero Cost

Two commands and you're talking to an AI:

```bash
# Terminal 1 — start the browser engine
anycli-daemon --provider duckduckgo

# Terminal 2 — start chatting
anycli --provider duckduckgo
```

```
AnyCLI — Duckduckgo
Type a prompt, or /help for commands. Ctrl-D to exit.

› What's the difference between async and parallel?
  Async is about waiting efficiently — one thread handles many tasks by
  yielding control while waiting for I/O. Parallel is about doing multiple
  things at the exact same time across multiple CPU cores...

› /stats
  Hour: 59 left   Day: 299 left   Burst: 1/5

› /save my-first-session
  Saved: my-first-session  (id=a3f8c1d2e4b5)
```

Or skip the REPL entirely and pipe it like any Unix tool:

```bash
anycli --provider duckduckgo "Summarise this file: $(cat main.py)"
git diff HEAD~1 | anycli --provider deepseek "Review this diff for bugs"
```

---

## Credential Setup (for DeepSeek, ChatGPT, Gemini, Qwen)

AnyCLI reads credentials from:
```
~/.local/share/anycli/providers/<provider>/cookies.json
~/.local/share/anycli/providers/<provider>/localstorage.json   # deepseek, qwen only
```

### Step-by-step

1. Log in to the provider's website in your normal browser.
2. Open **DevTools → Application → Cookies**.
3. Export all cookies for the domain as JSON using the [Cookie-Editor](https://cookie-editor.com/) browser extension (Export → JSON format).
4. Create the credentials directory and save the file:

```bash
mkdir -p ~/.local/share/anycli/providers/deepseek
chmod 700 ~/.local/share/anycli/providers/deepseek

# Paste your exported cookies JSON:
nano ~/.local/share/anycli/providers/deepseek/cookies.json
```

5. For **DeepSeek and Qwen** only — also export localStorage:
   - Open DevTools → Console
   - Run: `copy(JSON.stringify(localStorage))`
   - Save the output:

```bash
nano ~/.local/share/anycli/providers/deepseek/localstorage.json
```

6. Lock down the permissions:
```bash
chmod 600 ~/.local/share/anycli/providers/deepseek/*.json
```

7. Start the daemon and verify:
```bash
anycli-daemon --provider deepseek
# In another terminal:
anycli --provider deepseek
› /health
```

---

## Usage

### Daemon

```bash
# Start (runs in foreground — use tmux/screen or a systemd service to background it)
anycli-daemon --provider deepseek

# Show the browser window (useful for first-run auth and debugging)
anycli-daemon --provider deepseek --headed

# Debug logging
anycli-daemon --provider duckduckgo --verbose

# Custom state directory
anycli-daemon --provider chatgpt --base-dir /path/to/dir
```

### Client

```bash
# Interactive REPL
anycli

# One-shot query
anycli "What is the meaning of life?"

# Choose provider (must match the running daemon)
anycli --provider gemini

# Debug logging
anycli --verbose
```

### REPL Slash Commands

| Command | Description |
|---|---|
| `/help` | Show all commands |
| `/new` | Start a new conversation |
| `/list` | List saved conversations |
| `/load <id>` | Load a saved conversation (use 12-char prefix from `/list`) |
| `/save [title]` | Save current conversation with optional title |
| `/file <path>` | Stage a file to inline into your next prompt |
| `/auth` | Show credential setup instructions |
| `/stats` | Show rate-limit status and session info |
| `/health` | Check daemon and browser health |
| `/clear` | Clear the screen |
| `/exit` or `/quit` | Exit the REPL |

### Inlining Files with `@path`

Reference files directly in your prompts — they are injected as fenced code blocks:

```
› Explain this code: @src/main.py
› What's wrong with @tests/test_auth.py?
› Summarise all Python files: @src/**/*.py
```

Glob patterns are supported. The `/file` command also stages files for your next prompt.

---

## Docker / Container Usage

If running inside a Docker container without user namespaces, Chromium requires `--no-sandbox`. Enable it with:

```bash
export ANYCLI_NO_SANDBOX=1
anycli-daemon --provider duckduckgo
```

---

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│  anycli (REPL / one-shot)                               │
│  prompt_toolkit · rich · async JSON-RPC over Unix sock  │
└──────────────────────┬──────────────────────────────────┘
                       │ Unix socket (~/.local/share/anycli/<provider>_daemon.sock)
┌──────────────────────▼──────────────────────────────────┐
│  anycli-daemon                                          │
│  Playwright Chromium · rate limiter · conversation mgr  │
│  Provider plugins: deepseek, chatgpt, gemini, ...       │
└─────────────────────────────────────────────────────────┘
```

- **Daemon** runs the browser persistently — fast response, no cold-start per query.
- **Client** is a lightweight process that connects over IPC; multiple clients can share one daemon.
- **Providers** are Python classes defining DOM selectors and auth logic for each web UI.

---

## Limitations

- **Selector fragility:** Providers use DOM selectors that can break when sites update. Open an issue if a provider stops working.
- **Rate limits:** Web UIs enforce their own quotas. AnyCLI applies conservative local rate limits to avoid triggering them (60 req/hour, 300/day by default).
- **No true streaming:** Responses are delivered after the AI finishes generating (detected via stability polling), not word-by-word.
- **Browser context:** Conversation history lives in the browser tab. After a daemon restart, `/load` restores local turn history and navigates to the saved URL, but the full browser context may not perfectly match the original session.
- **Terms of Service:** Using automated web scraping likely violates each provider's ToS. Use responsibly and at your own risk.

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for dev setup, how to add a new provider, and PR guidelines.

```bash
pip install -e ".[dev]"
playwright install chromium
python -m pytest tests/
```

---

## License

MIT — see [LICENSE](LICENSE).
