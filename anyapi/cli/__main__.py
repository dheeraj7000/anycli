import anyio
import argparse
import logging
import os
import sys
from pathlib import Path

from rich.console import Console

from anyapi.cli.client import DaemonClient
from anyapi.providers import PROVIDERS

_DEFAULT_BASE = str(
    Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "anyapi"
)


async def one_shot(socket_path: Path, prompt: str):
    client = DaemonClient(socket_path)
    streamed_any = False
    exit_code = 0
    async for event in client.send_request("ask", {"prompt": prompt}):
        if event.event == "status":
            pass
        elif event.event == "token":
            sys.stdout.write(event.data)
            sys.stdout.flush()
            streamed_any = True
        elif event.event == "done":
            if streamed_any:
                sys.stdout.write("\n")
            else:
                text = event.data.get("text") if isinstance(event.data, dict) else None
                if text:
                    sys.stdout.write(text + "\n")
            sys.stdout.flush()
        elif event.event == "error":
            d = event.data if isinstance(event.data, dict) else {}
            print(f"\n[{d.get('kind', 'ERROR')}] {d.get('message', event.data)}", file=sys.stderr)
            exit_code = 1
    sys.exit(exit_code)


async def repl_main(socket_path: Path, provider_name: str):
    # Import here to avoid prompt_toolkit init when piping non-interactively
    from anyapi.cli.repl import Repl
    client = DaemonClient(socket_path)
    console = Console()
    repl = Repl(client, console=console, provider_name=provider_name)
    await repl.run()


def main():
    ap = argparse.ArgumentParser(
        prog="anyapi",
        description="Terminal client and reference integration — connect to a running self-served anyapi-daemon API server.",
        epilog=(
            "Examples:\n"
            "  anyapi                          # interactive REPL\n"
            "  anyapi \"What is Python?\"        # one-shot query\n"
            "  anyapi --provider duckduckgo    # use DuckDuckGo (no credentials needed)\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("prompt", nargs="?", help="If given, run one-shot and exit; otherwise start the interactive REPL")
    ap.add_argument(
        "--provider", "-p",
        default="deepseek",
        choices=PROVIDERS,
        help=f"Provider to connect to (default: deepseek). Must match the running daemon.",
    )
    ap.add_argument("--socket", help="Override daemon socket path")
    ap.add_argument(
        "--base-dir",
        default=_DEFAULT_BASE,
        help="Base directory used to locate the daemon socket (default: ~/.local/share/anyapi)",
    )
    ap.add_argument("--verbose", "-v", action="store_true", help="Enable DEBUG logging")
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )

    # Resolve socket path
    if args.socket:
        socket_path = Path(args.socket)
    else:
        base = Path(args.base_dir).expanduser()
        socket_path = base / f"{args.provider}_daemon.sock"

    if not socket_path.exists():
        print(
            f"Daemon socket not found at {socket_path}.\n"
            f"Start the daemon first:  anyapi-daemon --provider {args.provider}",
            file=sys.stderr,
        )
        sys.exit(2)

    if args.prompt:
        anyio.run(one_shot, socket_path, args.prompt)
    else:
        anyio.run(repl_main, socket_path, args.provider)


if __name__ == "__main__":
    main()
