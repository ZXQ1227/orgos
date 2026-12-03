#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" -ne 1 || ! -x "$1" ]]; then
  echo "Usage: $0 /absolute/path/to/orgos-runtime-supervisor" >&2
  exit 2
fi

BIN="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
UID_VALUE="$(id -u)"
DOMAIN="gui/$UID_VALUE"
LABEL="com.orgos.runtime-supervisor.integration.$UID_VALUE"
TMP_ROOT="$(mktemp -d "/tmp/og-la.XXXXXX")"
PLIST="$TMP_ROOT/$LABEL.plist"
SOCKET="$TMP_ROOT/run/runtime-supervisor.sock"
STATE="$TMP_ROOT/runtime/supervisor-state.json"
OUT="$TMP_ROOT/stdout.log"
ERR="$TMP_ROOT/stderr.log"
BOOTSTRAPPED=false

cleanup() {
  if [[ "$BOOTSTRAPPED" == true ]]; then
    launchctl bootout "$DOMAIN" "$PLIST" >/dev/null 2>&1 || true
  fi
  rm -rf "$TMP_ROOT"
}
trap cleanup EXIT

mkdir -p "$TMP_ROOT/run" "$TMP_ROOT/runtime"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$BIN</string></array>
  <key>EnvironmentVariables</key><dict>
    <key>ORGOS_SUPERVISOR_SOCKET_PATH</key><string>$SOCKET</string>
    <key>ORGOS_SUPERVISOR_STATE_PATH</key><string>$STATE</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>1</integer>
  <key>StandardOutPath</key><string>$OUT</string>
  <key>StandardErrorPath</key><string>$ERR</string>
</dict></plist>
EOF
plutil -lint "$PLIST"

launchctl bootstrap "$DOMAIN" "$PLIST"
BOOTSTRAPPED=true

wait_for_pid() {
  local previous_pid="${1:-}"
  for _ in $(seq 1 60); do
    local output pid
    output="$(launchctl print "$DOMAIN/$LABEL" 2>/dev/null || true)"
    pid="$(printf '%s\n' "$output" | awk '/^[[:space:]]*pid = / {print $3; exit}')"
    if [[ -n "$pid" && "$pid" != "$previous_pid" && -S "$SOCKET" ]]; then
      if python3 - "$SOCKET" <<'PY'
import json, socket, sys, uuid
client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
client.settimeout(1)
try:
    client.connect(sys.argv[1])
    request_id = str(uuid.uuid4())
    client.sendall((json.dumps({
        "protocolVersion": 1,
        "requestID": request_id,
        "operation": "GetStatus",
        "runtimeID": "local"
    }) + "\n").encode())
    data = b""
    while b"\n" not in data and len(data) < 65536:
        chunk = client.recv(4096)
        if not chunk:
            break
        data += chunk
    response = json.loads(data.split(b"\n", 1)[0])
    if response.get("requestID") != request_id or response.get("success") is not True:
        raise SystemExit(1)
except Exception:
    raise SystemExit(1)
finally:
    client.close()
PY
      then
        printf '%s' "$pid"
        return 0
      fi
    fi
    sleep 0.25
  done
  echo "Supervisor did not become ready; diagnostics follow:" >&2
  echo "--- launchctl print ---" >&2
  launchctl print "$DOMAIN/$LABEL" >&2 || true
  echo "--- process list ---" >&2
  ps -axo pid,ppid,state,command | grep -E "orgos-runtime-supervisor|PID" >&2 || true
  echo "--- socket/runtime directory ---" >&2
  ls -la "$TMP_ROOT" "$TMP_ROOT/run" "$TMP_ROOT/runtime" >&2 || true
  echo "--- stdout ---" >&2
  cat "$OUT" >&2 || true
  echo "--- stderr ---" >&2
  cat "$ERR" >&2 || true
  echo "--- state ---" >&2
  cat "$STATE" >&2 || true
  return 1
}

first_pid="$(wait_for_pid)"
launchctl kill SIGKILL "$DOMAIN/$LABEL"
second_pid="$(wait_for_pid "$first_pid")"
if [[ "$first_pid" == "$second_pid" ]]; then
  echo "LaunchAgent did not replace the crashed Supervisor process." >&2
  exit 1
fi

launchctl bootout "$DOMAIN" "$PLIST"
BOOTSTRAPPED=false
if launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1; then
  echo "Supervisor LaunchAgent remained loaded after explicit bootout." >&2
  exit 1
fi
sleep 2
if launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1; then
  echo "KeepAlive relaunched an explicitly unloaded Supervisor." >&2
  exit 1
fi

echo "LaunchAgent lifecycle verified: bootstrap, crash restart, explicit unload."
