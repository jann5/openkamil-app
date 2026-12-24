#!/usr/bin/env bash
# Aplikacja OpenKamil w trybie deweloperskim: to samo okno co po instalacji, ale prosto z kodu.
#   - ekrany (web/aplikacja) z serwera Vite: zmiana w src/ widać od razu, bez przeładowania;
#   - Kamil (src/openkamil) z .venv: po zmianie pliku .py restartuje się sam (watchfiles);
#   - osobne dane (~/Library/Application Support/OpenKamil Dev) i port 47625: zainstalowana aplikacja działa obok.
# Wymaga: uv sync, npm ci w desktop/ i w web/aplikacja/.
set -euo pipefail
cd "$(dirname "$0")"
REPO="$(cd .. && pwd)"
PORT_KAMILA="${OPENKAMIL_DEV_PORT:-47625}"
PORT_EKRANU=4330

[ -x "$REPO/.venv/bin/watchfiles" ] || (cd "$REPO" && uv sync --locked)
[ -d node_modules/electron ] || npm ci
[ -d "$REPO/web/aplikacja/node_modules" ] || (cd "$REPO/web/aplikacja" && npm ci)

VITE_PID=""
sprzatanie() { if [ -n "$VITE_PID" ]; then kill "$VITE_PID" 2>/dev/null || true; fi; }
trap sprzatanie EXIT

(cd "$REPO/web/aplikacja" && OPENKAMIL_API="http://127.0.0.1:$PORT_KAMILA" \
  npx vite --host 127.0.0.1 --port "$PORT_EKRANU" --strictPort) &
VITE_PID=$!
for _ in $(seq 1 60); do curl -sf "http://127.0.0.1:$PORT_EKRANU/" >/dev/null && break; sleep 0.5; done

echo "Dziennik Kamila: ~/Library/Application Support/OpenKamil Dev/kamil.log"
OPENKAMIL_DEV=1 OPENKAMIL_DEV_PORT="$PORT_KAMILA" OPENKAMIL_DEV_UI="http://127.0.0.1:$PORT_EKRANU" npx electron .
