#!/bin/sh
set -eu

DB_PATH="${JOB_AGENT_DB_PATH:-/data/job_agent.db}"
DB_DIR="$(dirname "$DB_PATH")"
IMPORT_INTERVAL="${JOB_AGENT_IMPORT_INTERVAL_SECONDS:-3600}"
AUTO_IMPORT="${JOB_AGENT_AUTO_IMPORT:-1}"

mkdir -p "$DB_DIR"

export JOB_AGENT_DB_PATH="$DB_PATH"

if [ "$AUTO_IMPORT" = "1" ]; then
  (
    python3 /app/app.py --import-now >/proc/1/fd/1 2>/proc/1/fd/2 || true
    while true; do
      sleep "$IMPORT_INTERVAL"
      python3 /app/app.py --import-now >/proc/1/fd/1 2>/proc/1/fd/2 || true
    done
  ) &
  IMPORT_PID=$!
  trap 'kill "$IMPORT_PID" 2>/dev/null || true' INT TERM EXIT
fi

exec python3 /app/app.py --host 0.0.0.0 --port "${PORT:-8890}"
