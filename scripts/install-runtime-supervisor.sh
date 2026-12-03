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

mkdir -p "$ROOT/bin" "$ROOT/run" "$ROOT/runtime" "$ROOT/logs/supervisor" "$AGENTS"
chmod 700 "$ROOT" "$ROOT/bin" "$ROOT/run" "$ROOT/runtime" "$ROOT/logs" "$ROOT/logs/supervisor"
install -m 700 "$SOURCE" "$BIN"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.orgos.runtime-supervisor</string>
  <key>ProgramArguments</key>
  <array><string>$BIN</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ProcessType</key><string>Background</string>
  <key>StandardOutPath</key><string>$ROOT/logs/supervisor/stdout.log</string>
  <key>StandardErrorPath</key><string>$ROOT/logs/supervisor/stderr.log</string>
</dict>
</plist>
EOF
chmod 600 "$PLIST"
plutil -lint "$PLIST"
launchctl bootout "gui/$(id -u)" "$PLIST" >/dev/null 2>&1 || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
launchctl kickstart -k "gui/$(id -u)/com.orgos.runtime-supervisor"
echo "Installed OrgOS Runtime Supervisor."
