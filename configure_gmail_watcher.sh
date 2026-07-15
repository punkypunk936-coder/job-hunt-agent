#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
EMAIL="${JOB_AGENT_GMAIL_EMAIL:-mani.arora03@gmail.com}"
SERVICE="job-agent-gmail-imap"

printf "Gmail app password for %s: " "$EMAIL"
stty -echo
read -r APP_PASSWORD
stty echo
printf "\n"

if [[ -z "$APP_PASSWORD" ]]; then
  echo "No app password entered."
  exit 1
fi

security delete-generic-password -a "$EMAIL" -s "$SERVICE" >/dev/null 2>&1 || true
security add-generic-password -a "$EMAIL" -s "$SERVICE" -w "$APP_PASSWORD" >/dev/null

echo "Stored Gmail app password in macOS Keychain for $EMAIL"
echo "Reinstalling LaunchAgent so the hourly job uses the latest runtime..."
"$SCRIPT_DIR/install_launchagent.sh"
