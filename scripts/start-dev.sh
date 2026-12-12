#!/usr/bin/env bash
# Pornește tot mediul de dezvoltare Clipper dintr-o singură comandă:
#   Redis (container) + API (uvicorn) + worker (RQ) + frontend (Vite).
#
# Folosire (din orice folder):
#   ./scripts/start-dev.sh                # tot
#   ./scripts/start-dev.sh --no-frontend  # fără frontend
#
# Ctrl+C oprește API-ul, worker-ul și frontendul. Redis rămâne pornit
# (îl oprești cu: docker stop clipper-redis / podman stop clipper-redis).
# Logurile sunt în logs/api.log, logs/worker.log, logs/frontend.log.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

WITH_FRONTEND=1
for arg in "$@"; do
  case "$arg" in
    --no-frontend) WITH_FRONTEND=0 ;;
    -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
    *) echo "Argument necunoscut: $arg" >&2; exit 1 ;;
  esac
done

LOG_DIR="$ROOT/logs"
mkdir -p "$LOG_DIR"
PIDS=()

info()  { printf '\033[1;35m▶\033[0m %s\n' "$*"; }
ok()    { printf '\033[1;32m✓\033[0m %s\n' "$*"; }
fail()  { printf '\033[1;31m✗\033[0m %s\n' "$*" >&2; }

cleanup() {
  echo
  info "Opresc API-ul, worker-ul și frontendul..."
  for pid in "${PIDS[@]}"; do
    pkill -TERM -P "$pid" 2>/dev/null || true   # copiii (vite, reloader-ul uvicorn)
    kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
  ok "Oprit. Redis rulează în continuare (${CONTAINER_TOOL:-docker} stop clipper-redis)."
}
trap cleanup EXIT INT TERM

# ---------------------------------------------------------------- verificări

if [[ ! -f .env ]]; then
  fail "Lipsește .env în $ROOT (copiază .env.example și completează ANTHROPIC_API_KEY)."
  exit 1
fi
if ! grep -q '^ANTHROPIC_API_KEY=..' .env; then
  fail "ANTHROPIC_API_KEY e gol în .env — selecția nu va putea apela Claude."
fi

# Python: venv-ul proiectului, dacă există; altfel python3 din sistem.
if [[ -x backend/.venv/bin/python ]]; then
  PY="backend/.venv/bin/python"
else
  PY="python3"
fi
if ! "$PY" -c "import app.main" 2>/dev/null; then
  fail "Pachetul backend nu e instalat pentru $PY. Rulează: $PY -m pip install -e \"backend[dev]\""
  exit 1
fi
ok "Python: $PY"

# ---------------------------------------------------------------- Redis

if command -v docker >/dev/null 2>&1; then
  CONTAINER_TOOL=docker
  REDIS_IMAGE=redis:7-alpine
elif command -v podman >/dev/null 2>&1; then
  CONTAINER_TOOL=podman
  REDIS_IMAGE=docker.io/library/redis:7-alpine
else
  fail "Nu am găsit nici docker, nici podman pentru Redis."
  exit 1
fi

if "$CONTAINER_TOOL" ps --format '{{.Names}}' | grep -qx clipper-redis; then
  ok "Redis rulează deja"
elif "$CONTAINER_TOOL" ps -a --format '{{.Names}}' | grep -qx clipper-redis; then
  info "Pornesc containerul Redis existent..."
  "$CONTAINER_TOOL" start clipper-redis >/dev/null
  ok "Redis pornit"
else
  info "Creez containerul Redis..."
  "$CONTAINER_TOOL" run -d --name clipper-redis -p 6379:6379 "$REDIS_IMAGE" >/dev/null
  ok "Redis pornit"
fi

# ---------------------------------------------------------------- API

info "Pornesc API-ul (log: logs/api.log)..."
"$PY" -m uvicorn app.main:app --reload --app-dir backend --port 8000 >"$LOG_DIR/api.log" 2>&1 &
PIDS+=($!)

for _ in $(seq 1 30); do
  if curl -fs http://localhost:8000/api/health >/dev/null 2>&1; then
    ok "API: http://localhost:8000/api/health"
    break
  fi
  sleep 0.5
done
if ! curl -fs http://localhost:8000/api/health >/dev/null 2>&1; then
  fail "API-ul nu răspunde. Ultimele linii din logs/api.log:"
  tail -n 20 "$LOG_DIR/api.log" >&2
  exit 1
fi

# ---------------------------------------------------------------- worker

info "Pornesc worker-ul (log: logs/worker.log)..."
"$PY" -m app.worker >"$LOG_DIR/worker.log" 2>&1 &
PIDS+=($!)
sleep 2
if ! kill -0 "${PIDS[-1]}" 2>/dev/null; then
  fail "Worker-ul s-a oprit. Ultimele linii din logs/worker.log:"
  tail -n 20 "$LOG_DIR/worker.log" >&2
  exit 1
fi
ok "Worker pornit"

# ---------------------------------------------------------------- frontend

if [[ $WITH_FRONTEND -eq 1 ]]; then
  if ! command -v npm >/dev/null 2>&1; then
    fail "npm nu e instalat (sudo dnf install nodejs). Continui fără frontend."
  else
    if [[ ! -d frontend/node_modules ]]; then
      info "Instalez dependențele frontend (prima dată, poate dura)..."
      (cd frontend && npm install) >"$LOG_DIR/frontend-install.log" 2>&1 || {
        fail "npm install a eșuat (vezi logs/frontend-install.log). Continui fără frontend."
        WITH_FRONTEND=0
      }
    fi
    if [[ $WITH_FRONTEND -eq 1 ]]; then
      info "Pornesc frontendul (log: logs/frontend.log)..."
      (cd frontend && exec npm run dev -- --port 5173) >"$LOG_DIR/frontend.log" 2>&1 &
      PIDS+=($!)
      sleep 3
      ok "Frontend: http://localhost:5173"
    fi
  fi
fi

# ---------------------------------------------------------------- gata

echo
ok "Totul rulează. Ctrl+C ca să opresc."
echo "  Test rapid:  curl -X POST http://localhost:8000/api/jobs/from-transcript -F \"transcript=@CALE/transcript.json\""
echo "  Loguri live: tail -f logs/worker.log"
echo

wait
