#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
export JOB_AGENT_DB_PATH="$HOME/Library/Application Support/job_agent/data/job_agent.db"
export JOB_AGENT_GMAIL_EMAIL="mani.arora03@gmail.com"
if [[ -z "${JOB_AGENT_GMAIL_APP_PASSWORD:-}" ]] && command -v security >/dev/null 2>&1; then
  JOB_AGENT_GMAIL_APP_PASSWORD="$(security find-generic-password -a "$JOB_AGENT_GMAIL_EMAIL" -s "job-agent-gmail-imap" -w 2>/dev/null || true)"
  export JOB_AGENT_GMAIL_APP_PASSWORD
fi

cd "$SCRIPT_DIR"
/usr/bin/python3 "$SCRIPT_DIR/app.py"
