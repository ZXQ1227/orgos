#!/usr/bin/env bash
set -euo pipefail

ROOT="$HOME/Library/Application Support/OrgOS"
PLIST="$HOME/Library/LaunchAgents/com.orgos.runtime-supervisor.plist"

launchctl bootout "gui/$(id -u)" "$PLIST" >/dev/null 2>&1 || true
rm -f "$PLIST"
rm -f "$ROOT/bin/orgos-runtime-supervisor"
rmdir "$ROOT/bin" 2>/dev/null || true
echo "Supervisor removed. Runtime data and logs were preserved."
