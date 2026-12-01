#!/usr/bin/env bash
# YEETUZ-X Dash launcher
cd "$(dirname "$0")" || exit 1
PORT="${1:-8899}"
echo "YEETUZ-X Dash -> http://localhost:${PORT}/"
exec python3 dash.py "$PORT"
