#!/usr/bin/env bash
# DUT Pulse frontend smoke —— 起后端 + 前端 dev,curl 入口和代理。
# 需要 $DUT_PULSE_DSN 指向一个 PG 实例。
set -euo pipefail

REPO=$(cd "$(dirname "$0")/.." && pwd)
cd "$REPO"

: "${DUT_PULSE_DSN:?must set DUT_PULSE_DSN=postgres://...}"

API_PORT="${API_PORT:-28000}"
WEB_PORT="${WEB_PORT:-5173}"
TMP=$(mktemp -d)

cleanup() {
    rc=$?
    [ -n "${API_PID:-}" ] && kill "$API_PID" 2>/dev/null || true
    [ -n "${WEB_PID:-}" ] && kill "$WEB_PID" 2>/dev/null || true
    if command -v lsof >/dev/null 2>&1; then
        pids=$(lsof -ti :"$WEB_PORT" 2>/dev/null || true)
        [ -n "$pids" ] && kill -9 $pids 2>/dev/null || true
        pids=$(lsof -ti :"$API_PORT" 2>/dev/null || true)
        [ -n "$pids" ] && kill -9 $pids 2>/dev/null || true
    fi
    rm -rf "$TMP"
    exit $rc
}
trap cleanup EXIT

# 1) seed (idempotent)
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

# 2) start backend (no scheduler, no SSH)
DUT_PULSE_SCHED=0 .venv/bin/uvicorn backend.app:app \
    --host 127.0.0.1 --port "$API_PORT" --log-level warning &
API_PID=$!
sleep 1

# 3) start frontend dev
( cd frontend && npm run dev -- --port "$WEB_PORT" --strictPort > "$TMP/vite.log" 2>&1 ) &
WEB_PID=$!

# wait for vite ready (up to 30s)
for i in $(seq 1 30); do
    if curl -sf "http://localhost:$WEB_PORT/" >/dev/null 2>&1; then break; fi
    sleep 1
done

if ! curl -sf "http://localhost:$WEB_PORT/" >/dev/null 2>&1; then
    echo "FAIL vite did not start within 30s; log:"
    cat "$TMP/vite.log" 2>/dev/null || true
    exit 1
fi

# 4) check SPA entry
HTML=$(curl -sf "http://localhost:$WEB_PORT/")
echo "$HTML" | grep -q 'id="root"' \
    && echo "  OK [spa-entry] contains <div id=\"root\">" \
    || { echo "FAIL spa-entry"; exit 1; }

# 5) check proxy
SUM=$(curl -sf "http://localhost:$WEB_PORT/api/summary")
echo "$SUM" | grep -q '"counts"' \
    && echo "  OK [proxy] /api/summary returns counts" \
    || { echo "FAIL proxy: $SUM"; exit 1; }

# 6) check static build
( cd frontend && npm run build > "$TMP/build.log" 2>&1 )
[ -f frontend/dist/index.html ] \
    && echo "  OK [build] dist/index.html exists" \
    || { echo "FAIL build"; cat "$TMP/build.log"; exit 1; }

echo "frontend smoke OK"
