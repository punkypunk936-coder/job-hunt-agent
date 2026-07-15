#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
IMPORT_LABEL="com.manvinder.job-agent"
SERVER_LABEL="com.manvinder.job-agent-server"
IMPORT_PLIST_PATH="$HOME/Library/LaunchAgents/${IMPORT_LABEL}.plist"
SERVER_PLIST_PATH="$HOME/Library/LaunchAgents/${SERVER_LABEL}.plist"
TARGET_DIR="$HOME/Library/Application Support/job_agent"
DOMAIN="gui/$(id -u)"

mkdir -p "$HOME/Library/LaunchAgents"
mkdir -p "$TARGET_DIR/data/logs"

if command -v rsync >/dev/null 2>&1; then
  rsync -a --exclude '__pycache__' --exclude 'data/job_agent.db' --exclude 'data/logs' "$SCRIPT_DIR/" "$TARGET_DIR/"
else
  cp -R "$SCRIPT_DIR/." "$TARGET_DIR/"
  rm -rf "$TARGET_DIR/__pycache__" "$TARGET_DIR/data/logs" >/dev/null 2>&1 || true
fi

if [[ ! -f "$TARGET_DIR/data/job_agent.db" && -f "$SCRIPT_DIR/data/job_agent.db" ]]; then
  mkdir -p "$TARGET_DIR/data"
  cp "$SCRIPT_DIR/data/job_agent.db" "$TARGET_DIR/data/job_agent.db"
fi

chmod +x "$TARGET_DIR/run_import.sh" >/dev/null 2>&1 || true
chmod +x "$TARGET_DIR/run_server.sh" >/dev/null 2>&1 || true
chmod +x "$TARGET_DIR/configure_gmail_watcher.sh" >/dev/null 2>&1 || true

cat >"$IMPORT_PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
  <dict>
    <key>Label</key>
    <string>${IMPORT_LABEL}</string>

    <key>WorkingDirectory</key>
    <string>${TARGET_DIR}</string>

    <key>ProgramArguments</key>
    <array>
      <string>${TARGET_DIR}/run_import.sh</string>
    </array>

    <key>StartInterval</key>
    <integer>3600</integer>

    <key>RunAtLoad</key>
    <true/>

    <key>EnvironmentVariables</key>
    <dict>
      <key>JOB_AGENT_DB_PATH</key>
      <string>${TARGET_DIR}/data/job_agent.db</string>
      <key>JOB_AGENT_GMAIL_EMAIL</key>
      <string>mani.arora03@gmail.com</string>
    </dict>

    <key>StandardOutPath</key>
    <string>${TARGET_DIR}/data/logs/launchd.stdout.log</string>
    <key>StandardErrorPath</key>
    <string>${TARGET_DIR}/data/logs/launchd.stderr.log</string>
  </dict>
</plist>
EOF

cat >"$SERVER_PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
  <dict>
    <key>Label</key>
    <string>${SERVER_LABEL}</string>

    <key>WorkingDirectory</key>
    <string>${TARGET_DIR}</string>

    <key>ProgramArguments</key>
    <array>
      <string>${TARGET_DIR}/run_server.sh</string>
    </array>

    <key>RunAtLoad</key>
    <true/>

    <key>KeepAlive</key>
    <true/>

    <key>EnvironmentVariables</key>
    <dict>
      <key>JOB_AGENT_DB_PATH</key>
      <string>${TARGET_DIR}/data/job_agent.db</string>
      <key>JOB_AGENT_GMAIL_EMAIL</key>
      <string>mani.arora03@gmail.com</string>
      <key>PYTHONUNBUFFERED</key>
      <string>1</string>
    </dict>

    <key>StandardOutPath</key>
    <string>${TARGET_DIR}/data/logs/server.stdout.log</string>
    <key>StandardErrorPath</key>
    <string>${TARGET_DIR}/data/logs/server.stderr.log</string>
  </dict>
</plist>
EOF

if command -v plutil >/dev/null 2>&1; then
  plutil -lint "$IMPORT_PLIST_PATH" >/dev/null
  plutil -lint "$SERVER_PLIST_PATH" >/dev/null
fi

load_service() {
  local label="$1"
  local plist_path="$2"
  local service="${DOMAIN}/${label}"

  /bin/launchctl bootout "$DOMAIN" "$plist_path" >/dev/null 2>&1 || true
  /bin/launchctl bootstrap "$DOMAIN" "$plist_path"
  /bin/launchctl enable "$service" >/dev/null 2>&1 || true
  /bin/launchctl kickstart -k "$service" >/dev/null 2>&1 || true
}

load_service "$IMPORT_LABEL" "$IMPORT_PLIST_PATH"
load_service "$SERVER_LABEL" "$SERVER_PLIST_PATH"

echo "Installed: ${DOMAIN}/${IMPORT_LABEL}"
echo "Installed: ${DOMAIN}/${SERVER_LABEL}"
echo "Check status: launchctl print ${DOMAIN}/${IMPORT_LABEL}"
echo "Check status: launchctl print ${DOMAIN}/${SERVER_LABEL}"
echo "Runtime path: $TARGET_DIR"
