"""Drive the REPL through a real PTY and verify it processes commands.

Requires a running daemon. Usage:
    anycli-daemon --provider deepseek &
    python test_repl_pty.py
"""
import os
import pty
import select
import sys
import time
from pathlib import Path

_DEFAULT_SOCKET = str(Path.home() / ".local" / "share" / "anycli" / "deepseek_daemon.sock")
SOCKET = os.environ.get("ANYCLI_SOCKET", _DEFAULT_SOCKET)

CMDS = [
    "/help\n",
    "/health\n",
    "/stats\n",
    "Reply with exactly the word 'banana' and nothing else.\n",
    "/list\n",
    "/save repl-test\n",
    "/quit\n",
]


def main():
    pid, fd = pty.fork()
    if pid == 0:
        os.environ["TERM"] = "xterm-256color"
        os.environ["COLUMNS"] = "120"
        os.environ["LINES"] = "40"
        os.execvp("python", ["python", "-m", "anycli.cli", "--socket", SOCKET])

    out = b""
    cmd_idx = 0
    start = time.time()
    last_send = 0.0

    while True:
        r, _, _ = select.select([fd], [], [], 1.0)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
            sys.stdout.write(chunk.decode(errors="replace"))
            sys.stdout.flush()

        now = time.time()
        if cmd_idx < len(CMDS) and (now - last_send) > 2.0:
            os.write(fd, CMDS[cmd_idx].encode())
            cmd_idx += 1
            last_send = now

        if cmd_idx >= len(CMDS) and (now - last_send) > 30:
            break
        if now - start > 180:
            break

    try:
        os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        pass

    text = out.decode(errors="replace")
    print("\n\n========== TRANSCRIPT CAPTURED ==========")
    checks = {
        "Help shown": "Slash commands" in text,
        "Health panel": "Health" in text or "composer_visible" in text,
        "Stats panel": "Rate limit" in text or "hour_remaining" in text or "Hour" in text,
        "Chat reply": "banana" in text.lower(),
        "List output": "repl-test" in text or "Saved" in text or "conversations" in text.lower(),
        "Save confirmed": "Saved" in text,
    }
    print()
    all_ok = True
    for name, ok in checks.items():
        print(f"  {'✓' if ok else '✗'} {name}")
        all_ok = all_ok and ok
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
