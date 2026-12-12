"""Start the web app: ``python -m server`` (or ``./start.sh``, which builds the page first)."""

from __future__ import annotations

import argparse
import os
import threading
import webbrowser
from pathlib import Path

import uvicorn

from .app import create_app
from .hosted import HostedConfig

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WEB_DIST = PROJECT_ROOT / "web" / "dist"


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m server", description="Marketing Engine web app"
    )
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--demo",
        action="store_true",
        help="replay scripted runs instead of calling the API; nothing is spent",
    )
    parser.add_argument("--no-open", action="store_true", help="do not open the browser")
    parser.add_argument(
        "--hosted",
        action="store_true",
        help="serve the public online demo (see server/hosted.py); listens on all interfaces",
    )
    args = parser.parse_args()

    if args.hosted or os.environ.get("OE_HOSTED") == "1":
        port = int(os.environ.get("PORT", args.port))
        # The demo starts from demo-data/, a committed snapshot; the project's own data
        # folders are git-ignored and only exist on the owner's computer.
        seed = PROJECT_ROOT / "demo-data"
        config = HostedConfig.from_env(seed if seed.is_dir() else PROJECT_ROOT)
        app = create_app(demo=args.demo, static_dir=WEB_DIST, hosted=config)
        print(f"Outreach Engine online demo listening on port {port}" + ("  (demo mode)" if args.demo else ""))
        # Public by design in this mode: the rules in server/hosted.py keep it safe to be.
        uvicorn.run(app, host="0.0.0.0", port=port, log_level="info", proxy_headers=True)
        return

    url = f"http://127.0.0.1:{args.port}"
    app = create_app(demo=args.demo, static_dir=WEB_DIST)
    print(f"Marketing Engine is running at {url}" + ("  (demo mode)" if args.demo else ""))
    print("Press Ctrl-C to stop.")
    if not args.no_open:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    # Bound to this machine only: the app has no login and can spend API credit.
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
