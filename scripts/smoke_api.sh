#!/usr/bin/env bash
# DUT Pulse API smoke — start tmp uvicorn, seed a host, curl 5 endpoints.
# 需要 $DUT_PULSE_DSN 指向一个干净的 PG 实例(本地 docker 或远端)。
set -euo pipefail

REPO=$(cd "$(dirname "$0")/.." && pwd)
cd "$REPO"

: "${DUT_PULSE_DSN:?must set DUT_PULSE_DSN=postgres://...}"

PORT="${PORT:-18099}"
trap 'rc=$?; [ -n "${PID:-}" ] && kill "$PID" 2>/dev/null || true; exit $rc' EXIT

.venv/bin/python -c "
import asyncio, os
from backend.repo import make_repo
from backend.models import HostIn

async def seed():
    repo = make_repo(os.environ['DUT_PULSE_DSN'])
    await repo.init()
    try:
        existing = await repo.get_host_by_target('root@127.0.0.1')
        if existing is None:
            await repo.add_host(HostIn(hostname='smoke', ssh_target='root@127.0.0.1'))
        print('seeded')
    finally:
        await repo.close()
asyncio.run(seed())
"

DUT_PULSE_SCHED=0 .venv/bin/uvicorn backend.app:app \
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

echo "smoke OK"
