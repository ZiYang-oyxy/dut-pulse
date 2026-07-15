#!/usr/bin/env bash
set -euo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd)
remote="$repo/scripts/remote.sh"
smoke_helpers="$repo/scripts/_smoke_helpers.sh"

grep -F 'HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:${REMOTE_PORT}/health}"' "$remote" >/dev/null
grep -F 'BASE_URL="${BASE_URL:-http://127.0.0.1:${REMOTE_PORT}}"' "$remote" >/dev/null
grep -F 'HEALTH_URL=$(shell_quote "$HEALTH_URL")' "$remote" >/dev/null
grep -F 'BASE_URL=$(shell_quote "$BASE_URL")' "$remote" >/dev/null
grep -F -- "--exclude='*.egg-info/'" "$remote" >/dev/null
grep -F -- "--exclude='backend/api/'" "$remote" >/dev/null
grep -F 'local target="root@127.0.0.1:1"' "$smoke_helpers" >/dev/null

echo "remote health config smoke: OK"
