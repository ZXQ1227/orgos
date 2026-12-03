#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" -ne 1 || ! -x "$1" ]]; then
  echo "Usage: $0 /absolute/path/to/orgos-runtime-supervisor" >&2
  exit 2
fi

SOURCE="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
ROOT="$HOME/Library/Application Support/OrgOS"
BIN="$ROOT/bin/orgos-runtime-supervisor"
AGENTS="$HOME/Library/LaunchAgents"
PLIST="$AGENTS/com.orgos.runtime-supervisor.plist"
LABEL="com.orgos.runtime-supervisor"
DOMAIN="gui/$(id -u)"

mkdir -p "$ROOT/bin" "$ROOT/run" "$ROOT/runtime" "$ROOT/logs/supervisor" "$AGENTS"
chmod 700 "$ROOT" "$ROOT/bin" "$ROOT/run" "$ROOT/runtime" "$ROOT/logs" "$ROOT/logs/supervisor"

# Replace the helper atomically while preserving an already loaded LaunchAgent.
TMP="$BIN.new"
install -m 700 "$SOURCE" "$TMP"
mv -f "$TMP" "$BIN"

if [[ ! -f "$PLIST" ]]; then
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>$BIN</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ProcessType</key><string>Background</string>
  <key>ThrottleInterval</key><integer>5</integer>
  <key>StandardOutPath</key><string>$ROOT/logs/supervisor/stdout.log</string>
  <key>StandardErrorPath</key><string>$ROOT/logs/supervisor/stderr.log</string>
</dict>
</plist>
EOF
  chmod 600 "$PLIST"
fi

plutil -lint "$PLIST" >/dev/null
if ! launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1; then
  launchctl bootstrap "$DOMAIN" "$PLIST"
fi

# Do not kickstart -k here: an already-running Supervisor is independent of
# the Desktop app and must not be restarted just because the UI was reopened.
echo "OrgOS Runtime Supervisor is installed and loaded."
