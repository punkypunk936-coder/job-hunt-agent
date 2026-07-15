#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

LOG_DIR="$SCRIPT_DIR/data/logs"
mkdir -p "$LOG_DIR"

export JOB_AGENT_GMAIL_EMAIL="${JOB_AGENT_GMAIL_EMAIL:-mani.arora03@gmail.com}"
if [[ -z "${JOB_AGENT_GMAIL_APP_PASSWORD:-}" ]] && command -v security >/dev/null 2>&1; then
  JOB_AGENT_GMAIL_APP_PASSWORD="$(security find-generic-password -a "$JOB_AGENT_GMAIL_EMAIL" -s "job-agent-gmail-imap" -w 2>/dev/null || true)"
  export JOB_AGENT_GMAIL_APP_PASSWORD
fi

STAMP="$(date '+%Y-%m-%d %H:%M:%S %Z')"
echo "[$STAMP] Starting hourly sync"
/usr/bin/python3 "$SCRIPT_DIR/app.py" --hourly-sync >>"$LOG_DIR/hourly-import.log" 2>>"$LOG_DIR/hourly-import.err.log"
echo "[$STAMP] Hourly sync finished"
