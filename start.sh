#!/bin/sh
# Start Marketing Engine in the browser: one command, everything local.
#
#   ./start.sh            the real app (runs use your API credit, after a confirmation)
#   ./start.sh --demo     scripted runs for trying the interface; nothing is spent
#   ./start.sh --port 9000
#
# The page is rebuilt only when its source has changed since the last build.
set -e
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
  echo "No .venv folder yet. Set it up once with:"
  echo "  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
  exit 1
fi
# Every package the server imports as it starts. A folder set up before the Google link
# was added is missing the last three, and the app would stop with an import error.
if ! .venv/bin/python -c "import fastapi, uvicorn, requests, google_auth_oauthlib, keyring" 2>/dev/null; then
  echo "Installing the app's Python packages (first run, or new ones after an update)"
  .venv/bin/pip install --quiet -r requirements.txt
fi

needs_build=no
if [ ! -f web/dist/index.html ]; then
  needs_build=yes
elif [ -n "$(find web/src web/index.html web/package.json web/vite.config.ts -newer web/dist/index.html -print -quit)" ]; then
  needs_build=yes
fi

if [ "$needs_build" = yes ]; then
  if ! command -v npm >/dev/null 2>&1; then
    echo "Node.js is needed to build the page. Install it from https://nodejs.org and run this again."
    exit 1
  fi
  if [ ! -d web/node_modules ]; then
    echo "Installing the page's packages (first run only)"
    (cd web && npm ci --silent --no-fund --no-audit)
  fi
  echo "Building the page"
  (cd web && npm run build --silent)
fi

exec .venv/bin/python -m server "$@"
