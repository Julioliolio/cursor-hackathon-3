#!/usr/bin/env bash
# SHOW ME — THE GAME SHOW · one-command launcher.
# Starts a cloudflared HTTPS tunnel (so phones get camera access) + the game server,
# then prints the projector URL and the public phone URL. Ctrl-C stops everything.
#
#   ./run.sh                  # 2 teams (default)
#   GAME_TEAMS=4 ./run.sh     # N teams (2–8)
#   PY=.venv/bin/python ./run.sh     # use a specific python
#   ./run.sh --local          # NO tunnel (for the split-screen fallback / LAN dev)
set -uo pipefail
cd "$(dirname "$0")"
PY="${PY:-python}"
PORT="${PORT:-8000}"
TEAMS="${GAME_TEAMS:-2}"
BASE=""; CF_PID=""

cleanup() { [ -n "$CF_PID" ] && kill "$CF_PID" 2>/dev/null || true; }
trap cleanup EXIT INT TERM

if [ "${1:-}" != "--local" ]; then
  if command -v cloudflared >/dev/null 2>&1; then
    echo "▸ starting cloudflared tunnel…"
    TUNLOG=".cloudflared.log"; : > "$TUNLOG"
    cloudflared tunnel --url "http://localhost:${PORT}" >"$TUNLOG" 2>&1 &
    CF_PID=$!
    for _ in $(seq 1 30); do
      BASE="$(grep -Eo 'https://[-a-z0-9]+\.trycloudflare\.com' "$TUNLOG" | grep -v '://api\.' | head -1)"
      [ -n "$BASE" ] && break
      sleep 1
    done
    [ -z "$BASE" ] && echo "⚠ no tunnel URL yet (see .cloudflared.log). Use --local + split_source.py, or paste a URL on the display."
  else
    echo "⚠ cloudflared not installed (brew install cloudflared). Running without a tunnel."
  fi
fi

echo ""
echo "=================================================================="
echo "  PROJECTOR (open on the laptop driving the screen):"
echo "      http://localhost:${PORT}/display"
echo "  PHONE URL (auto-loaded into the QR codes): ${BASE:-<none — paste on display, or use --local>}"
echo "  TEAMS: ${TEAMS}   (change on the display before START)"
echo "=================================================================="
echo "  PUBLIC_URL=${BASE}"
echo ""

GAME_TEAMS="$TEAMS" PUBLIC_BASE_URL="$BASE" "$PY" -m uvicorn --app-dir . server:app --port "$PORT" --log-level warning
