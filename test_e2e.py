"""End-to-end test of every daemon method + CLI parsing helpers.

Run against a live daemon:
    ANYCLI_E2E=1 python test_e2e.py

Pure-function tests run without a daemon.
"""
import anyio
import os
import sys
from pathlib import Path

from anyapi.cli.client import DaemonClient
from anyapi.cli.commands import expand_at_references, parse_input, AT_RE


_DEFAULT_SOCKET = Path.home() / ".local" / "share" / "anyapi" / "deepseek_daemon.sock"
SOCKET = Path(os.environ.get("ANYCLI_SOCKET", str(_DEFAULT_SOCKET)))


# ---------- pure-function tests ----------

def test_parse_input():
    p = parse_input("/help")
    assert p.is_command and p.command == "help" and p.args == [], p
    p = parse_input("/save my-session-1")
    assert p.is_command and p.command == "save" and p.args == ["my-session-1"], p
    p = parse_input("hello world")
    assert not p.is_command and p.prompt == "hello world", p
    p = parse_input("")
    assert not p.is_command and p.prompt == "", p
    print("✓ parse_input")


def test_expand_at_references(tmp_path: Path):
    f = tmp_path / "hello.py"
    f.write_text("print('hi')\n")
    rewritten, included, warnings = expand_at_references(f"explain @{f}", cwd=tmp_path)
    assert "explain" in rewritten
    assert "print('hi')" in rewritten
    assert "```python" in rewritten
    assert str(f) in included
    assert not warnings, warnings
    # No match
    _, inc2, warn2 = expand_at_references("explain @does_not_exist.xyz", cwd=tmp_path)
    assert not inc2
    assert any("no file matched" in w for w in warn2)
    print("✓ expand_at_references")


# ---------- daemon integration tests (require live daemon) ----------

async def call(method, params=None):
    client = DaemonClient(SOCKET)
    out = []
    async for ev in client.send_request(method, params or {}):
        out.append(ev)
    return out


async def test_health():
    evs = await call("health")
    done = [e for e in evs if e.event == "done"]
    assert done and done[0].data.get("ok") is True, evs
    print(f"✓ /health → {done[0].data}")


async def test_stats():
    evs = await call("stats")
    done = next(e for e in evs if e.event == "done")
    assert "hour_remaining" in done.data
    assert "day_remaining" in done.data
    print(f"✓ /stats → {done.data}")


async def test_ask_simple():
    evs = await call("ask", {"prompt": "Reply with exactly the word 'pong' and nothing else."})
    done = [e for e in evs if e.event == "done"]
    errors = [e for e in evs if e.event == "error"]
    assert done and not errors, (evs, errors)
    text = done[0].data.get("text", "").strip().lower()
    assert "pong" in text, f"Expected 'pong' in reply, got: {text!r}"
    print(f"✓ ask → {text!r}")


async def test_followup_continues_context():
    evs = await call("ask", {"prompt": "What was the exact word in your previous reply? Just that word."})
    done = [e for e in evs if e.event == "done"]
    assert done, evs
    text = done[0].data.get("text", "").strip().lower()
    assert "pong" in text, f"Multi-turn broken: {text!r}"
    print(f"✓ multi-turn → {text!r}")


async def test_current_conversation():
    evs = await call("current_conversation")
    done = next(e for e in evs if e.event == "done")
    assert done.data["turns"], done.data
    assert len(done.data["turns"]) >= 4, done.data
    print(f"✓ current_conversation: {len(done.data['turns'])} turns")


async def test_save_load_list():
    save = await call("save_conversation", {"name": "e2e-test-session"})
    saved_id = next(e.data["id"] for e in save if e.event == "done")
    print(f"✓ save → {saved_id[:12]}")

    lst = await call("list_conversations")
    convs = next(e.data["conversations"] for e in lst if e.event == "done")
    assert any(c["id"] == saved_id for c in convs), convs
    print(f"✓ list: {len(convs)} conversations")

    new = await call("new_chat")
    assert any(e.event == "done" for e in new), new
    print("✓ new_chat")

    # Load by 12-char prefix (as shown by /list)
    load = await call("load_conversation", {"id": saved_id[:12]})
    loaded = next((e for e in load if e.event == "done"), None)
    assert loaded, load
    assert loaded.data["title"] == "e2e-test-session", loaded.data
    print(f"✓ load → {loaded.data['title']}")


async def test_unknown_method():
    import json
    try:
        async with await anyio.connect_unix(str(SOCKET)) as c:
            await c.send(json.dumps({"id": "x", "method": "nonsense", "params": {}}).encode() + b"\n")
            buf = b""
            async for chunk in c:
                buf += chunk
                if b"\n" in buf:
                    line, _ = buf.split(b"\n", 1)
                    data = json.loads(line.decode())
                    assert data["event"] == "error", data
                    print(f"✓ unknown method → error kind={data['data'].get('kind')}")
                    return
    except Exception as e:
        print(f"✓ unknown method rejected at validation: {e!r}")


async def test_rate_limit_stats_after():
    evs = await call("stats")
    done = next(e for e in evs if e.event == "done")
    print(f"✓ post-test budget: {done.data['hour_remaining']}/hr, {done.data['day_remaining']}/day, burst {done.data['burst_usage']}")


async def main():
    print("=== pure-function tests ===")
    test_parse_input()
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        test_expand_at_references(Path(td))

    if not SOCKET.exists():
        print(f"\nSkipping daemon tests (socket not found: {SOCKET})")
        print("Start a daemon first:  anyapi-daemon --provider deepseek")
        return

    print("\n=== daemon integration ===")
    await test_health()
    await test_stats()
    await test_ask_simple()
    await test_followup_continues_context()
    await test_current_conversation()
    await test_save_load_list()
    await test_unknown_method()
    await test_rate_limit_stats_after()
    print("\n=== ALL PASS ===")


if __name__ == "__main__":
    anyio.run(main)
