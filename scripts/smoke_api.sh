#!/usr/bin/env bash
# DUT Pulse API smoke — start tmp uvicorn, seed a host, curl 5 endpoints.
set -euo pipefail

REPO=$(cd "$(dirname "$0")/.." && pwd)
cd "$REPO"

PORT="${PORT:-18099}"
TMP=$(mktemp -d)
DB="$TMP/db.sqlite"
trap 'rc=$?; [ -n "${PID:-}" ] && kill "$PID" 2>/dev/null || true; rm -rf "$TMP"; exit $rc' EXIT

.venv/bin/python -c "
from backend.db import init_db, add_host
from backend.models import HostIn
conn = init_db('$DB')
add_host(conn, HostIn(hostname='smoke', ssh_target='root@127.0.0.1'))
print('seeded')
"

DUT_PULSE_DB="$DB" .venv/bin/uvicorn backend.app:app \
    --host 127.0.0.1 --port "$PORT" --log-level warning &
PID=$!
sleep 2

BASE="http://127.0.0.1:$PORT"

assert_contains() {
    local name="$1" body="$2" needle="$3"
    if [[ "$body" == *"$needle"* ]]; then
        echo "  OK [$name] contains '$needle'"
    else
        echo "  FAIL [$name] body=$body"
        exit 1
    fi
}

H=$(curl -sf "$BASE/health"); assert_contains health "$H" '"ok":true'
S=$(curl -sf "$BASE/api/summary"); assert_contains summary "$S" '"counts"'
HL=$(curl -sf "$BASE/api/hosts"); assert_contains hosts_list "$HL" '"smoke"'
SG=$(curl -sf "$BASE/api/settings"); assert_contains settings_get "$SG" '"load_busy_thr"'
SP=$(curl -sf -X PATCH "$BASE/api/settings" -H 'content-type: application/json' -d '{"stale_days": 3}')
assert_contains settings_patch "$SP" '"stale_days":3'

echo "smoke OK"
