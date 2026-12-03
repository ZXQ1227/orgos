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

binary_changed=false
if ! cmp -s "$SOURCE" "$BIN" 2>/dev/null; then
  TMP="$BIN.new"
  install -m 700 "$SOURCE" "$TMP"
  mv -f "$TMP" "$BIN"
  binary_changed=true
fi

PLIST_TMP="$PLIST.new"
cat > "$PLIST_TMP" <<EOF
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
plutil -lint "$PLIST_TMP" >/dev/null
plist_changed=false
if ! cmp -s "$PLIST_TMP" "$PLIST" 2>/dev/null; then
  mv -f "$PLIST_TMP" "$PLIST"
  chmod 600 "$PLIST"
  plist_changed=true
else
  rm -f "$PLIST_TMP"
fi

loaded=false
if launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1; then
  loaded=true
fi

if [[ "$loaded" == false ]]; then
  launchctl bootstrap "$DOMAIN" "$PLIST"
elif [[ "$binary_changed" == true || "$plist_changed" == true ]]; then
  # Relaunch only when the installed executable or service definition changed.
  launchctl kickstart -k "$DOMAIN/$LABEL"
fi

echo "OrgOS Runtime Supervisor is installed and loaded."
