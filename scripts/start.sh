#!/usr/bin/env bash
set -euo pipefail

BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${PORT:-3000}"
export BACKEND_URL="${BACKEND_URL:-http://127.0.0.1:${BACKEND_PORT}}"

python3 - <<'PY'
from sqlalchemy import inspect
from backend.db import get_engine
from alembic import command
from alembic.config import Config

cfg = Config("alembic.ini")
engine = get_engine()
insp = inspect(engine)
tables = set(insp.get_table_names())
if "alembic_version" not in tables and "shipments" in tables:
    command.stamp(cfg, "head")
else:
    command.upgrade(cfg, "head")
PY

python3 scripts/migrate_verify_db.py >/dev/null

python3 -m uvicorn backend.main:app --host 127.0.0.1 --port "${BACKEND_PORT}" &
UVICORN_PID=$!
NEXT_PID=""

cleanup() {
  if [ -n "${NEXT_PID}" ]; then
    kill -TERM "${NEXT_PID}" 2>/dev/null || true
    wait "${NEXT_PID}" 2>/dev/null || true
  fi
  kill -TERM "${UVICORN_PID}" 2>/dev/null || true
  wait "${UVICORN_PID}" 2>/dev/null || true
}
trap cleanup EXIT
trap 'cleanup; exit 0' INT TERM

READY=0
for _ in $(seq 1 60); do
  if ! kill -0 "${UVICORN_PID}" 2>/dev/null; then
    echo "FastAPI backend exited unexpectedly during startup" >&2
    exit 1
  fi
  if python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:${BACKEND_PORT}/api/health', timeout=1)" >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 0.25
done

if [ "${READY}" -ne 1 ]; then
  echo "Timed out waiting for FastAPI backend on port ${BACKEND_PORT}" >&2
  exit 1
fi

npx next start -p "${FRONTEND_PORT}" -H 0.0.0.0 &
NEXT_PID=$!

# Keep supervision portable (macOS Bash 3.2 lacks wait -n): exit if either child dies unexpectedly.
while kill -0 "${UVICORN_PID}" 2>/dev/null && kill -0 "${NEXT_PID}" 2>/dev/null; do
  sleep 1
done

echo "A required child process exited unexpectedly" >&2
exit 1
