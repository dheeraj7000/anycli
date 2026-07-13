import anyio
import argparse
import logging
import os
import stat
import sys
from pathlib import Path

from anyapi.daemon.ratelimit import Limiter, LimiterConfig
from anyapi.daemon.conversation import ConversationManager
from anyapi.daemon.server import DaemonServer
from anyapi.providers import PROVIDERS, get_provider_class, ProviderConfig

logger = logging.getLogger("anyapi.daemon")

_DEFAULT_BASE = str(
    Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "anyapi"
)


def _check_perm(p: Path, label: str, required: bool = True):
    try:
        st = p.stat()
        if st.st_mode & (stat.S_IRGRP | stat.S_IROTH):
            print(
                f"ERROR: {label} at {p} is group/world-readable "
                f"(mode {oct(st.st_mode & 0o777)}).\n"
                f"Fix with:  chmod 600 {p}",
                file=sys.stderr,
            )
            sys.exit(2)
    except FileNotFoundError:
        if required:
            logger.error(f"{label} not found at {p}")
            sys.exit(2)
        else:
            logger.debug(f"{label} not found at {p} (optional for this provider)")


def _check_playwright_browsers() -> None:
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            exe = p.chromium.executable_path
            if not Path(exe).exists():
                raise FileNotFoundError(exe)
    except Exception:
        print(
            "ERROR: Playwright Chromium browser not found.\n"
            "Run:   playwright install chromium\n",
            file=sys.stderr,
        )
        sys.exit(1)


async def main_async(args):
    base = Path(args.base_dir).expanduser()
    base.mkdir(parents=True, exist_ok=True)

    provider_name = args.provider
    ProviderClass = get_provider_class(provider_name)

    # Resolve paths — provider-specific subdirectories
    provider_dir = base / "providers" / provider_name
    provider_dir.mkdir(parents=True, exist_ok=True)
    provider_dir.chmod(0o700)

    cookies_path = Path(args.cookies).expanduser() if args.cookies else provider_dir / "cookies.json"
    localstorage_path = Path(args.localstorage).expanduser() if args.localstorage else provider_dir / "localstorage.json"
    socket_path = Path(args.socket).expanduser() if args.socket else base / f"{provider_name}_daemon.sock"
    limiter_state_path = provider_dir / "limiter_state.json"
    conv_storage_dir = provider_dir / "conversations"
    debug_dir = provider_dir / "debug"
    profile_dir = provider_dir / "browser_profile"

    # Check auth files only if the provider needs them
    if ProviderClass.NEEDS_COOKIES:
        # Also check legacy paths for deepseek backward compat
        if provider_name == "deepseek" and not cookies_path.exists():
            legacy = base / "deepseek_cookies.json"
            if legacy.exists():
                cookies_path = legacy
        _check_perm(cookies_path, "cookies", required=ProviderClass.NEEDS_LOGIN)

    if ProviderClass.NEEDS_LOCALSTORAGE:
        if provider_name == "deepseek" and not localstorage_path.exists():
            legacy = base / "deepseek_localstorage.json"
            if legacy.exists():
                localstorage_path = legacy
        _check_perm(localstorage_path, "localstorage", required=ProviderClass.NEEDS_LOGIN)

    # Build provider config
    config = ProviderConfig(
        name=provider_name,
        url=ProviderClass.URL,
        cookies_path=cookies_path if ProviderClass.NEEDS_COOKIES else None,
        localstorage_path=localstorage_path if ProviderClass.NEEDS_LOCALSTORAGE else None,
        headless=not args.headed,
        user_data_dir=profile_dir,
        debug_dir=debug_dir,
        needs_cookies=ProviderClass.NEEDS_COOKIES,
        needs_localstorage=ProviderClass.NEEDS_LOCALSTORAGE,
        needs_login=ProviderClass.NEEDS_LOGIN,
    )

    provider = ProviderClass(config)
    limiter = Limiter(LimiterConfig(), state_path=limiter_state_path)
    conv_manager = ConversationManager(conv_storage_dir)

    logger.info(f"Starting provider: {provider_name}")
    await provider.start()

    server = DaemonServer(provider, limiter, conv_manager, socket_path)
    logger.info(f"Starting IPC server on {socket_path}...")
    try:
        await server.run()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Stopping...")
    finally:
        await provider.close()


def main():
    ap = argparse.ArgumentParser(
        prog="anyapi-daemon",
        description="Self-served API server — automates provider web UIs via Playwright to power chatbots, CLIs, and agents.",
        epilog=(
            "Examples:\n"
            "  anyapi-daemon --provider duckduckgo          # no credentials needed\n"
            "  anyapi-daemon --provider deepseek --headed   # show browser (debug/auth)\n"
            "  anyapi-daemon --provider chatgpt -v          # verbose logging\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "--provider", "-p",
        default="deepseek",
        choices=PROVIDERS,
        help=f"Chat provider to use (default: deepseek). Options: {', '.join(PROVIDERS)}",
    )
    ap.add_argument(
        "--base-dir",
        default=_DEFAULT_BASE,
        help="Base directory for state, config, and sockets (default: ~/.local/share/anyapi)",
    )
    ap.add_argument("--cookies", help="Override path to cookies.json for this provider")
    ap.add_argument("--localstorage", help="Override path to localstorage.json for this provider")
    ap.add_argument("--socket", help="Override Unix socket path")
    ap.add_argument("--headed", action="store_true", help="Show the browser window (useful for auth setup and debugging)")
    ap.add_argument("--verbose", "-v", action="store_true", help="Enable DEBUG logging")
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    _check_playwright_browsers()

    try:
        anyio.run(main_async, args)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
