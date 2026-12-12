#!/bin/sh
# Double-click this file in Finder to start Marketing Engine.
#
# A Terminal window opens, the app starts, and its page opens in your browser.
# To stop the app, close that Terminal window (or press Ctrl-C in it).
# If the app is already running, this just opens its page.

cd "$(dirname "$0")" || exit 1
URL="http://127.0.0.1:8000"

if curl -s -o /dev/null --max-time 2 "$URL/api/status"; then
  echo "Marketing Engine is already running. Opening it in your browser."
  open "$URL"
  exit 0
fi

echo "Starting Marketing Engine. Keep this window open while you use it."
echo "To stop the app, close this window."
echo
./start.sh
result=$?

if [ "$result" -ne 0 ]; then
  echo
  echo "Marketing Engine did not start, or stopped with a problem. The reason is above."
  printf "Press Return to close this window. "
  read -r _
fi
exit "$result"
