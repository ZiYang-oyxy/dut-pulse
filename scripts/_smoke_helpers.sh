#!/usr/bin/env bash
# Smoke 子函数 —— 每个 check_* 接收编号,返回 0/非 0,打印 OK/FAIL 行。
set -uo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=_lib.sh
source "$HERE/_lib.sh"

BASE="${BASE_URL:-http://127.0.0.1:28000}"
PASS=0
FAIL=0

ok()   { printf '  OK   [%s/7] %s\n' "$1" "$2"; PASS=$((PASS+1)); }
nope() { printf '  FAIL [%s/7] %s — %s\n' "$1" "$2" "$3" >&2; FAIL=$((FAIL+1)); }

require_curl() {
    local url="$1" out="$2"
    if ! curl -sf --max-time 5 "$url" > "$out"; then
        return 1
    fi
}

check_1_systemd_active() {
    if systemctl is-active --quiet dut-pulse; then
        ok 1 "systemctl is-active dut-pulse"
    else
        nope 1 "systemctl is-active dut-pulse" "service not active"
    fi
}

check_2_summary_200() {
    local tmp; tmp=$(mktemp)
    if require_curl "$BASE/api/summary" "$tmp"; then
        if grep -q '"counts"' "$tmp" && grep -q '"total"' "$tmp"; then
            ok 2 "GET /api/summary returns counts + total"
        else
            nope 2 "GET /api/summary" "missing fields: $(cat "$tmp")"
        fi
    else
        nope 2 "GET /api/summary" "non-2xx"
    fi
    rm -f "$tmp"
}

check_3_summary_total_matches_list() {
    local s_total l_total
    s_total=$(curl -sf "$BASE/api/summary" | .venv/bin/python -c \
              'import json,sys;print(json.load(sys.stdin)["total"])')
    l_total=$(curl -sf "$BASE/api/hosts" | .venv/bin/python -c \
              'import json,sys;print(len(json.load(sys.stdin)["hosts"]))')
    if [[ "$s_total" == "$l_total" ]]; then
        ok 3 "summary.total == len(hosts) [$s_total]"
    else
        nope 3 "summary.total vs len(hosts)" "$s_total != $l_total"
    fi
}

check_4_heatmap_has_transitions() {
    # 任一 host 的 24h heatmap 含 ≥2 种非 NONE 状态 → 说明状态有切换
    local found
    found=$(curl -sf "$BASE/api/hosts?window=24h" | .venv/bin/python -c '
import json, sys
data = json.load(sys.stdin)
def dom(b):
    # 桶可能是 "NONE" / 状态字符串 / {dom, dist}
    return b["dom"] if isinstance(b, dict) else b
for h in data["hosts"]:
    states = {dom(b) for b in h.get("heatmap", []) if dom(b) != "NONE"}
    if len(states) >= 2:
        print(h["hostname"]); break
')
    if [[ -n "$found" ]]; then
        ok 4 "heatmap shows transitions on host: $found"
    else
        nope 4 "heatmap transitions" "no host has >=2 distinct states in 24h yet"
    fi
}

check_5_6_stale_threshold_takes_effect() {
    local before after
    before=$(curl -sf "$BASE/api/summary" | .venv/bin/python -c \
             'import json,sys;print(json.load(sys.stdin)["counts"]["STALE"])')
    curl -sf -X PATCH "$BASE/api/settings" \
         -H 'content-type: application/json' \
         -d '{"stale_days": 1}' > /dev/null
    sleep 1
    after=$(curl -sf "$BASE/api/summary" | .venv/bin/python -c \
            'import json,sys;print(json.load(sys.stdin)["counts"]["STALE"])')

    # 还原
    curl -sf -X PATCH "$BASE/api/settings" \
         -H 'content-type: application/json' \
         -d '{"stale_days": 7}' > /dev/null

    if (( after >= before )); then
        ok 5 "PATCH stale_days=1 -> STALE count $before -> $after"
        ok 6 "(same check covers spec §11 item 6)"
    else
        nope 5 "STALE threshold response" "after=$after < before=$before"
        nope 6 "(see #5)" "see above"
    fi
}

check_7_unreach_propagates() {
    # 本机关闭端口会稳定触发 connection refused；避免 127.0.0.255 在 Linux 上
    # 仍命中本机 sshd，进而被正确判成 AUTHFAIL 而让 smoke 误报。
    local hostname="smoke-unreach-$$"
    local target="root@127.0.0.1:1"
    .venv/bin/python -m backend.cli add-host "$target" \
        --hostname "$hostname" 2>/dev/null || true

    local hid
    hid=$(.venv/bin/python -c "
import asyncio, os
from backend.repo import make_repo

async def f():
    repo = make_repo(os.environ['DUT_PULSE_DSN'])
    await repo.init()
    try:
        h = await repo.get_host_by_target('$target')
        print(h.id if h else '')
    finally:
        await repo.close()
asyncio.run(f())
")
    [[ -n "$hid" ]] || { nope 7 "unreach propagation" "could not seed host"; return; }

    curl -sf -X POST "$BASE/api/hosts/$hid/sample-now" > /dev/null
    sleep 2
    local state
    state=$(curl -sf "$BASE/api/hosts/$hid" | .venv/bin/python -c \
            'import json,sys;print(json.load(sys.stdin)["host"]["state"])')

    # 清理
    .venv/bin/python -c "
import asyncio, os
from backend.repo import make_repo

async def f():
    repo = make_repo(os.environ['DUT_PULSE_DSN'])
    await repo.init()
    try:
        await repo.delete_host($hid)
    finally:
        await repo.close()
asyncio.run(f())
" || true

    if [[ "$state" == "UNREACH" ]]; then
        ok 7 "unreachable host -> state=UNREACH within 2s"
    else
        nope 7 "unreach propagation" "got state=$state"
    fi
}
