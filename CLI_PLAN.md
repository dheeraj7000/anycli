# DeepSeek CLI — Implementation Plan

A Gemini-CLI / Qwen-Code-style terminal assistant powered by DeepSeek's web
chat (no API key needed). This document is the build spec — hand it to the
implementing AI as-is.

Prerequisite reading: [`DEEPSEEK_AUTOMATION.md`](./DEEPSEEK_AUTOMATION.md) —
covers the auth trick, selectors, and known risks.

---

## 1. Goals & non-goals

### Goals (MVP)
- Interactive REPL: type prompt → see streamed response.
- Multi-turn conversations: each turn continues the same chat (no fresh chat per query).
- Slash commands: `/new`, `/clear`, `/save`, `/load`, `/file`, `/quit`, `/help`, `/stats`.
- `@path/to/file` references — inline a file's content into the prompt.
- Streaming output (token-by-token as DeepSeek streams).
- Persistent rate-limit enforcement (survives restarts).
- Clear failure modes: dead session, WAF challenge, selector breakage → actionable messages.

### Stretch goals (post-MVP)
- Code-edit commands (apply DeepSeek's response as a patch).
- Shell command execution loop (like Qwen Code's tool calls).
- Project context (auto-load `CLAUDE.md`-equivalent at session start).
- Theming.

### Non-goals
- Bypass auth or scrape without a logged-in user.
- Multi-account / pool of accounts (rate-limit dodging at scale — out of scope, easy to abuse).
- A real Anthropic/OpenAI-compatible API server (could come later as a separate layer).

---

## 2. Architecture

Two processes:

```
┌─────────────────┐   Unix socket / TCP   ┌──────────────────────┐
│  CLI client     │ ────── JSON-RPC ────► │  Daemon              │
│  (Node or Py)   │ ◄─── streamed text ── │  (Python+Playwright) │
└─────────────────┘                       └──────────────────────┘
                                                    │
                                                    ▼
                                          ┌──────────────────────┐
                                          │  Headless Chromium   │
                                          │  chat.deepseek.com   │
                                          └──────────────────────┘
```

### Why a daemon
- Browser cold start is 3–5s; persistent context makes interactive feel snappy.
- Lets all rate limiting / session state live in one place.
- Conversation continuity: same browser tab → no "new chat" per message.
- Multiple CLIs (different terminals) can attach to the same session.

### Why not just one process
- You can ship that too as `--no-daemon` mode for simplicity (subprocess Playwright per query). Slower but no IPC.
- Default to daemon mode in shipped builds.

### Suggested language stack
- **Daemon:** Python 3.11+. Already has working Playwright reference. `asyncio` + `playwright.async_api`.
- **CLI client:** Python (use [`prompt_toolkit`](https://python-prompt-toolkit.readthedocs.io/) for REPL — handles multi-line, history, completions cleanly). Single-language stack keeps things simple.
- **IPC:** Unix domain socket carrying newline-delimited JSON. (Use TCP loopback on Windows.)

---

## 3. Component breakdown

```
deepseek_cli/
├── daemon/
│   ├── __init__.py
│   ├── server.py          # IPC server, request dispatcher
│   ├── browser.py         # Playwright session wrapper
│   ├── conversation.py    # Multi-turn state for one chat tab
│   ├── auth.py            # Load/validate cookies + localStorage
│   ├── selectors.py       # All DOM selectors (one place to update)
│   ├── ratelimit.py       # Token bucket + persistent counters
│   ├── health.py          # Heartbeat + recovery
│   └── __main__.py        # `python -m deepseek_cli.daemon`
├── cli/
│   ├── __init__.py
│   ├── repl.py            # prompt_toolkit REPL
│   ├── commands.py        # Slash-command handlers
│   ├── client.py          # IPC client
│   ├── render.py          # Streaming markdown renderer (rich)
│   └── __main__.py        # `python -m deepseek_cli` (entrypoint)
├── shared/
│   ├── protocol.py        # JSON-RPC message types (dataclasses)
│   └── config.py          # Paths, defaults
├── tests/
└── pyproject.toml
```

---

## 4. IPC protocol

Newline-delimited JSON. Two roles:

### Client → Daemon

```json
{ "id": "uuid", "method": "ask",        "params": { "prompt": "..." } }
{ "id": "uuid", "method": "new_chat",   "params": {} }
{ "id": "uuid", "method": "stats",      "params": {} }
{ "id": "uuid", "method": "health",     "params": {} }
{ "id": "uuid", "method": "reload_auth","params": {} }
{ "id": "uuid", "method": "shutdown",   "params": {} }
```

### Daemon → Client

```json
{ "id": "uuid", "event": "token",  "data": "...partial text..." }
{ "id": "uuid", "event": "done",   "data": { "text": "full reply", "tokens": 312 } }
{ "id": "uuid", "event": "error",  "data": { "kind": "WAF_CHALLENGE", "message": "..." } }
{ "id": "uuid", "event": "status", "data": { "stage": "navigating" | "typing" | "waiting" | "streaming" } }
```

Error kinds (be specific so the CLI can render different UX per kind):
`SESSION_EXPIRED`, `WAF_CHALLENGE`, `CAPTCHA`, `RATE_LIMITED`,
`SELECTOR_BROKEN`, `NETWORK`, `TIMEOUT`, `INTERNAL`.

---

## 5. Browser session lifecycle

`daemon/browser.py` exposes:

```python
class BrowserSession:
    async def start(self) -> None         # launch_persistent_context
    async def ensure_chat_loaded(self) -> None
    async def new_chat(self) -> None      # click "new chat" button
    async def send(self, prompt: str) -> AsyncIterator[str]  # yields tokens
    async def close(self) -> None
    async def health_check(self) -> HealthStatus
```

Key behaviors:

- **Persistent context** (`launch_persistent_context(user_data_dir=...)`) so the SPA's IndexedDB/localStorage actually persists between daemon restarts. Cookies+localStorage are still seeded explicitly on first launch.
- **Single page kept open**. We do NOT close+reopen between turns.
- **`new_chat()`** clicks the "+ New chat" button instead of navigating. Faster, less suspicious.
- **`send()`** streams: poll `inner_text()` every 250ms on the active assistant bubble and `yield` the delta. Stop when stable for 2s OR a "Stop generating" button disappears.
- **Health check** runs every 60s: visit `chat.deepseek.com`, confirm URL is not `/sign_in`, confirm textarea is visible.

### Initial DOM probes the daemon performs at startup

1. URL is not `/sign_in` after page load.
2. `textarea` is visible within 30s.
3. (Optional) `localStorage.userToken` is set as expected.

If any fail → emit `SESSION_EXPIRED` and refuse to accept requests until
`reload_auth` is called.

---

## 6. Rate limit enforcement

DeepSeek does **not** publish per-account rate limits. We need defensive
guardrails so we never get IP-banned or WAF-challenged.

### Strategy: layered

| Layer                 | Mechanism                                                                                | Default                                        |
| --------------------- | ---------------------------------------------------------------------------------------- | ---------------------------------------------- |
| 1. Min spacing        | At least N seconds between any two requests                                              | **3 s** (with ±500 ms jitter)                  |
| 2. Token bucket (hour)| Capacity H, refill H/hour                                                                | **60 req/hour**                                |
| 3. Token bucket (day) | Capacity D, refill D/day                                                                 | **300 req/day**                                |
| 4. Burst guard        | Max K requests in any sliding 60-second window                                           | **5 in 60s**                                   |
| 5. Backoff on errors  | Exponential w/ jitter on any `RATE_LIMITED`/`WAF_CHALLENGE`                              | 30s → 60s → 2m → 5m → 15m → 1h, cap 1h        |
| 6. Hard pause         | After 3 consecutive WAF/captcha hits → halt and require user action                      | Surface error, accept no more requests         |

All thresholds configurable via `~/.config/deepseek_cli/config.toml`.

### Implementation: `daemon/ratelimit.py`

```python
@dataclass
class Limits:
    min_spacing_s: float = 3.0
    hour_cap: int = 60
    day_cap: int = 300
    burst_window_s: int = 60
    burst_cap: int = 5

@dataclass
class State:
    last_request_at: float
    hour_bucket: TokenBucket          # capacity=hour_cap, refill=hour_cap/3600
    day_bucket: TokenBucket           # capacity=day_cap, refill=day_cap/86400
    sliding_window: Deque[float]      # request timestamps
    backoff_until: float | None
    consecutive_failures: int

class Limiter:
    async def acquire(self) -> None:
        """Block until a request is allowed, or raise RateLimited if forbidden."""

    def record_success(self) -> None: ...
    def record_failure(self, kind: str) -> None: ...
    def stats(self) -> dict: ...
    def persist(self) -> None: ...     # write state to ~/.local/share/deepseek_cli/limiter.json
    def restore(self) -> None: ...
```

Persist state to disk so a daemon restart doesn't reset the buckets. Use
atomic write (tmp + rename).

### Why these specific defaults

| Default              | Reasoning                                                                                       |
| -------------------- | ----------------------------------------------------------------------------------------------- |
| 3s min spacing       | Faster than that looks bot-like. Slower than that is barely-perceptible for interactive use.    |
| 60/hour              | Roughly 1/min sustained. Heavy interactive use stays under; abuse can't drift far past.         |
| 300/day              | About 5 hours of moderate use. Hard ceiling.                                                    |
| 5 in 60s burst       | Allows quick follow-ups but stops loops.                                                        |
| Exponential backoff  | Standard defensive pattern; cap 1h so a session can recover.                                    |

These are deliberately conservative. The implementing AI should make them
easy to tune *upward* via config but log a warning if a user sets values that
significantly exceed defaults.

---

## 7. Conversation state

`daemon/conversation.py`:

```python
@dataclass
class Turn:
    role: Literal["user", "assistant"]
    text: str
    timestamp: float

@dataclass
class Conversation:
    id: str                    # uuid
    title: str                 # auto-generated from first prompt
    turns: list[Turn]
    deepseek_chat_url: str     # the actual chat.deepseek.com/c/... URL
```

- The DeepSeek chat page already has multi-turn memory. We don't need to re-send history; the browser tab IS the history.
- Local mirror exists for `/save`, `/load`, `/history`, scrollback.
- `/new` creates a new DeepSeek chat (clicks "New chat" button) AND a new local `Conversation` record.
- `/load <id>` navigates the browser to that chat URL and restores local state.

Persisted at `~/.local/share/deepseek_cli/conversations/<id>.json`.

---

## 8. CLI client UX

`prompt_toolkit` REPL. Looks like:

```
DeepSeek CLI · 60/hr · 287/day remaining
Conversation: "Refactoring the auth module"

> Explain the codebase structure
[streaming response with rich markdown rendering...]

> @src/main.py how does this work?
[file content auto-injected before the question]

> /save my-session
saved → ~/.local/share/deepseek_cli/conversations/my-session.json

> /quit
```

### Slash commands

| Command          | Behavior                                                                |
| ---------------- | ----------------------------------------------------------------------- |
| `/new`           | Start a new DeepSeek chat + new local conversation                       |
| `/clear`         | Clear screen only                                                       |
| `/save [name]`   | Save local conversation transcript                                      |
| `/load <name>`   | Restore a conversation (navigates browser to that chat URL)             |
| `/list`          | List saved conversations                                                |
| `/file <path>`   | Same as `@path` but more explicit                                       |
| `/stats`         | Show rate-limit usage (hour/day/burst), session age, uptime              |
| `/auth`          | Run credential-refresh flow                                             |
| `/health`        | Ask daemon for health status                                            |
| `/help`          | Show all commands                                                       |
| `/quit`, `/exit` | Close client (daemon keeps running unless `--with-daemon`)              |

### `@path` syntax

- Pattern `@<path>` in input → read file, wrap in fenced code block with the path as the language label, inline into the prompt before sending.
- Cap file size at e.g. 256 KB; warn and truncate beyond.
- Cap total inlined content per prompt at e.g. 1 MB.
- Glob expansion: `@src/**/*.py` → inline each matched file with a header.

### Streaming rendering

Use [`rich`](https://rich.readthedocs.io/) `Live` + `Markdown` to render the
response as it arrives. Buffer until at least a sentence boundary or 200ms
between renders to avoid flicker.

### History
- Up-arrow recall of past prompts via `prompt_toolkit`'s `FileHistory` at `~/.local/share/deepseek_cli/history`.

---

## 9. Failure modes and recovery

The implementing AI must wire every failure into a specific error kind and a
specific recovery action:

| Trigger                                            | Error kind         | Recovery                                                                                 |
| -------------------------------------------------- | ------------------ | ---------------------------------------------------------------------------------------- |
| URL becomes `/sign_in`                             | `SESSION_EXPIRED`  | Daemon refuses new `ask` calls. CLI prompts user to run `/auth`.                          |
| Captcha image / iframe appears                     | `CAPTCHA`          | If `--headed` available, raise visible window for manual solve. Else: refuse.             |
| WAF interstitial detected (specific DOM marker)    | `WAF_CHALLENGE`    | Backoff, retry once. If still present: pause limiter, surface error.                       |
| `textarea` not visible after 30s                   | `SELECTOR_BROKEN`  | Take debug screenshot to `~/.cache/deepseek_cli/debug-<ts>.png`. Fail fast.               |
| Response stream not advancing for 30s              | `TIMEOUT`          | Re-check DOM. If still alive, extend; else cancel turn.                                    |
| Browser process died                                | `INTERNAL`         | Restart Playwright; replay last request once.                                              |
| Limiter `acquire()` would wait > 60s               | `RATE_LIMITED`     | Return immediately with wait estimate, let CLI decide whether to queue.                    |

Every error: include `kind`, human message, optional `retry_after` seconds,
optional `debug_path`.

---

## 10. Configuration

`~/.config/deepseek_cli/config.toml`:

```toml
[auth]
cookies_path     = "~/.config/deepseek_cli/cookies.json"
localstorage_path = "~/.config/deepseek_cli/localstorage.json"

[browser]
headless = true
user_data_dir = "~/.local/share/deepseek_cli/browser_profile"
viewport_w = 1280
viewport_h = 800

[ratelimit]
min_spacing_s = 3.0
hour_cap      = 60
day_cap       = 300
burst_window_s = 60
burst_cap      = 5

[ui]
theme = "default"          # default | mono | dark
stream_render_min_interval_ms = 200
```

Config precedence: CLI flag > env var (`DEEPSEEK_CLI_*`) > config file > built-in default.

---

## 11. Build phases (suggested order for the implementing AI)

### Phase 0 — scaffolding
- `pyproject.toml`, package layout, `prompt_toolkit` + `rich` + `playwright` deps.
- Empty CLI entrypoint that opens REPL with no functionality.

### Phase 1 — daemon + browser
- Implement `auth.py`, `browser.py` (port logic from `deepseek_chat.py`).
- Implement `server.py` with one method: `ask` (non-streaming first).
- IPC over Unix socket.
- Smoke test: `deepseek-cli` opens REPL, sends prompt, gets response.

### Phase 2 — streaming
- Refactor `browser.send()` to yield deltas.
- Wire IPC streaming events (`token`/`done`).
- Use `rich.Live` for incremental render.

### Phase 3 — rate limiting
- Implement `ratelimit.py` with persistence.
- Wire into `server.py` before each `ask`.
- `/stats` command.

### Phase 4 — multi-turn + history
- `conversation.py`, `/new`, `/save`, `/load`, `/list`.
- `@file` and `/file <path>`.

### Phase 5 — failure handling
- Specific error kinds, recovery paths, screenshots on selector failure.
- `/health`, `/auth` flows.

### Phase 6 — polish
- Theming, prompt completion (commands, file paths after `@`).
- `--no-daemon` one-shot mode.
- Docs.

### Phase 7 (stretch) — agentic
- Patch application from response code blocks.
- Optional shell-tool loop (with explicit user confirmation gate per command).

---

## 12. Testing strategy

| Layer        | Test                                                                                  |
| ------------ | ------------------------------------------------------------------------------------- |
| `auth.py`    | Unit: cookie normalization (Cookie-Editor → Playwright). All `sameSite` variants.     |
| `ratelimit.py` | Unit: token bucket math, burst window, persistence round-trip.                       |
| `browser.py` | Integration: against a fake HTML page that mimics DeepSeek's DOM (selectors only).    |
| End-to-end   | Manual: real account, send 3 messages, run `/save` → `/load`, verify continuity.       |
| Failure injection | Force `/sign_in` redirect, force textarea-missing, force long stalls — confirm correct error kinds. |

E2E against the real site should be gated behind an env flag (`DEEPSEEK_CLI_E2E=1`)
to avoid eating rate budget in CI.

---

## 13. Security notes for the implementing AI

- `cookies.json` and `localstorage.json` are credentials. Default file mode `0600`. Refuse to start if world-readable.
- Never log full token values. Truncate to 8 chars + `...` in logs.
- `@file` reads must be cwd-rooted by default. Reject absolute paths unless `--allow-absolute` is set. Reject paths outside cwd (path traversal).
- Daemon socket: place in `$XDG_RUNTIME_DIR/deepseek_cli.sock` with mode `0600`.
- No automatic credential refresh. Always require explicit user action to install new credentials.

---

## 14. Open questions / known unknowns

1. **Exact rate limits**: DeepSeek does not publish them. Defaults above are estimates; need empirical tuning.
2. **Captcha frequency**: depends on IP reputation. May be near-zero from a residential IP, common from datacenter IPs.
3. **`userToken` lifetime**: appears stable but unconfirmed. Add a "last validated" timestamp and probe weekly.
4. **TOS**: This automates a web UI rather than using the official API. Users should read DeepSeek's ToS before deploying widely. Build the CLI as a personal-use tool, not a multi-tenant service.
5. **Reasoner / Search modes**: DeepSeek's UI has "Instant" / "Expert" / "Vision" toggles. Out of MVP scope; expose later as `/model <name>`.

---

## 15. Deliverables checklist (handoff to implementing AI)

- [ ] `deepseek_cli/` package implementing phases 0–5.
- [ ] `deepseek-cli` console_scripts entrypoint via `pyproject.toml`.
- [ ] Smoke test: from a fresh checkout + valid credentials + `pip install -e .`, `deepseek-cli` opens a REPL that can send and receive a message.
- [ ] All defaults in section 6 and 10 implemented.
- [ ] README with: setup, credential extraction (link to `DEEPSEEK_AUTOMATION.md`), config reference, troubleshooting.
- [ ] No secrets committed; `.gitignore` covers `cookies.json`, `localstorage.json`, `browser_profile/`.
