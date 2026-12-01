#!/bin/sh
set -eu
mkdir -p /run/orgos-sandbox
rm -f /run/orgos-sandbox/sandbox.sock
exec uvicorn orgos_sandbox.app:app --host 127.0.0.1 --port 8081 --uds /run/orgos-sandbox/sandbox.sock
