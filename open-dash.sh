#!/usr/bin/env bash
# Open YEETUZ-X Dash: start the server if it isn't already running, then open it
# in a clean app window. Used by the pinned launcher.
PORT=8899
URL="http://localhost:${PORT}/"
DIR="$(cd "$(dirname "$0")" && pwd)"

listening() { (exec 3<>"/dev/tcp/127.0.0.1/${PORT}") 2>/dev/null; }

if ! listening; then
  cd "$DIR" || exit 1
  LOG="${XDG_STATE_HOME:-$HOME/.local/state}/yeetuz-x-dash.log"; mkdir -p "$(dirname "$LOG")"
  setsid python3 dash.py "$PORT" >"$LOG" 2>&1 </dev/null &
  for _ in $(seq 1 20); do
    listening && break
    sleep 0.25
  done
fi

# Open in the already-running browser as a normal tab. This reuses the existing
# instance (near-zero extra RAM — important on this memory-constrained box) and is
# reliable, unlike --app which just forwards to the running session without a window.
# For a standalone app window instead, swap the chromium line for:
#   exec chromium --app="$URL" --class=yeetuz-x-dash --user-data-dir="$HOME/.local/share/yeetuz-x-dash/chrome"
if command -v chromium >/dev/null 2>&1; then
  exec chromium "$URL"
elif command -v google-chrome >/dev/null 2>&1; then
  exec google-chrome "$URL"
else
  exec xdg-open "$URL"
fi
