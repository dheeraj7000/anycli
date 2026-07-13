"""Slash-command parsing and `@path` file inlining for the REPL."""
import glob
import os
import re
import warnings as _warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

MAX_FILE_BYTES = 256 * 1024
MAX_TOTAL_INLINE_BYTES = 1024 * 1024

# matches "@path/to/file" or "@'quoted path'" — non-space tokens after @
AT_RE = re.compile(r"@([^\s'\"]+|'[^']+'|\"[^\"]+\")")


@dataclass
class ParsedInput:
    is_command: bool
    command: str | None = None
    args: list[str] | None = None
    prompt: str | None = None


def parse_input(raw: str) -> ParsedInput:
    s = raw.strip()
    if not s:
        return ParsedInput(is_command=False, prompt="")
    if s.startswith("/"):
        parts = s.split(maxsplit=1)
        cmd = parts[0][1:].lower()
        rest = parts[1] if len(parts) > 1 else ""
        args = rest.split() if rest else []
        return ParsedInput(is_command=True, command=cmd, args=args)
    return ParsedInput(is_command=False, prompt=raw)


def _strip_quotes(s: str) -> str:
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        return s[1:-1]
    return s


def _expand_one(pattern: str, cwd: Path) -> list[Path]:
    # Resolve relative to cwd so globs work predictably
    matched = glob.glob(str(cwd / pattern), recursive=True)
    if not matched and Path(pattern).is_absolute() and Path(pattern).exists():
        matched = [pattern]
    return [Path(p).resolve() for p in matched]


def _lang_from_ext(p: Path) -> str:
    ext = p.suffix.lstrip(".").lower()
    mapping = {
        "py": "python", "js": "javascript", "ts": "typescript", "tsx": "tsx",
        "jsx": "jsx", "rs": "rust", "go": "go", "java": "java", "kt": "kotlin",
        "rb": "ruby", "php": "php", "cs": "csharp", "c": "c", "h": "c",
        "cpp": "cpp", "hpp": "cpp", "cc": "cpp", "swift": "swift",
        "sh": "bash", "bash": "bash", "zsh": "bash", "fish": "fish",
        "json": "json", "toml": "toml", "yaml": "yaml", "yml": "yaml",
        "md": "markdown", "html": "html", "css": "css", "scss": "scss",
        "sql": "sql", "xml": "xml", "dockerfile": "dockerfile",
    }
    return mapping.get(ext, "")


def expand_at_references(text: str, cwd: Path | None = None) -> tuple[str, list[str], list[str]]:
    """Replace @path references with fenced code blocks.

    Returns (rewritten_text, included_paths, warnings).
    Files outside cwd are skipped unless they are absolute paths explicitly typed.
    """
    cwd = cwd or Path.cwd()
    included: list[str] = []
    warn_list: list[str] = []
    total_bytes = 0

    def replace(match: re.Match) -> str:
        nonlocal total_bytes
        raw = _strip_quotes(match.group(1))
        paths = _expand_one(raw, cwd)
        if not paths:
            warn_list.append(f"@{raw}: no file matched")
            return match.group(0)

        blocks: list[str] = []
        for p in paths:
            if not p.exists() or not p.is_file():
                warn_list.append(f"@{p}: not a regular file")
                continue
            # Path traversal guard: skip files outside cwd (unless absolute ref)
            try:
                p.relative_to(cwd)
            except ValueError:
                if not Path(raw).is_absolute():
                    warn_list.append(f"@{p}: outside working directory, skipped")
                    continue
            try:
                size = p.stat().st_size
            except OSError as e:
                warn_list.append(f"@{p}: stat failed ({e})")
                continue
            if total_bytes + min(size, MAX_FILE_BYTES) > MAX_TOTAL_INLINE_BYTES:
                warn_list.append(f"@{p}: total inline budget {MAX_TOTAL_INLINE_BYTES} bytes exceeded, skipping rest")
                break
            try:
                with p.open("rb") as fh:
                    data = fh.read(MAX_FILE_BYTES + 1)
            except OSError as e:
                warn_list.append(f"@{p}: read failed ({e})")
                continue
            truncated = len(data) > MAX_FILE_BYTES
            if truncated:
                data = data[:MAX_FILE_BYTES]
                warn_list.append(f"@{p}: truncated at {MAX_FILE_BYTES} bytes")
            try:
                content = data.decode("utf-8")
            except UnicodeDecodeError:
                warn_list.append(f"@{p}: not utf-8 text, skipping")
                continue
            total_bytes += len(data)
            included.append(str(p))
            lang = _lang_from_ext(p)
            try:
                rel = p.relative_to(cwd)
                label = str(rel)
            except ValueError:
                label = str(p)
            block = f"```{lang}\n# {label}\n{content}\n```"
            blocks.append(block)
        return "\n\n".join(blocks) if blocks else match.group(0)

    rewritten = AT_RE.sub(replace, text)
    return rewritten, included, warn_list


HELP_TEXT = """\
Slash commands:
  /new                 Start a fresh chat (new conversation in the provider)
  /clear               Clear the terminal screen
  /save [name]         Save the current conversation (optionally rename it)
  /load <id|prefix>    Load a saved conversation by its 12-char ID prefix
  /list                List saved conversations
  /file <path>         Stage a file to inline into your next prompt
  /stats               Show rate-limit status and active provider
  /health              Probe daemon + browser health
  /auth                Show how to set up or refresh credentials
  /help                This message
  /quit, /exit         Exit the CLI

@path/to/file          Inline a file inside any prompt. Glob OK: @src/**/*.py

Providers (no credentials needed):  duckduckgo, copilot, huggingchat, perplexity, you
Providers (credentials required):   deepseek, chatgpt, gemini, qwen

Start API server: anyapi-daemon --provider <name>
Connect client:   anyapi --provider <name>
"""


AUTH_HELP = """\
To set up or refresh credentials for your provider:

  1. Log in to the provider's web chat in your browser.
  2. Install the Cookie-Editor extension and use Export -> JSON.
  3. Save the exported JSON to:
       ~/.local/share/anyapi/providers/<provider>/cookies.json
  4. For providers that need localStorage (deepseek, qwen):
       Open DevTools Console and run: copy(JSON.stringify(localStorage))
       Save the result to:
       ~/.local/share/anyapi/providers/<provider>/localstorage.json
  5. Lock down the file permissions:
       chmod 600 ~/.local/share/anyapi/providers/<provider>/*.json
  6. Run /health to verify. If it still fails, restart the API server.

No-login providers (duckduckgo, huggingchat, copilot, perplexity, you):
  These work without any credentials — just start the API server.
"""
