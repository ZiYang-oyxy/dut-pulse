#!/usr/bin/env bash
# DUT Pulse upgrade —— 假定代码已 git pull / rsync 到 $REPO,这里只同步依赖 + 重启。
#
# 环境变量:
#   SCOPE=full|backend|frontend  (默认 full)
#       backend  — 跳过前端构建(只动后端时用,快很多)
#       frontend — 跳过 pip install(只动前端时用)
#       full     — 全做(原行为)
#   SKIP_PIP=1     强制跳过 pip install
#   SKIP_FRONTEND=1 强制跳过前端构建
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/.." && pwd)
# shellcheck source=_lib.sh
source "$HERE/_lib.sh"

require_dut_user
cd "$REPO"

SCOPE="${SCOPE:-full}"
case "$SCOPE" in
    full|backend|frontend) ;;
    *) fail "invalid SCOPE: $SCOPE (want full|backend|frontend)";;
esac

do_pip=1
do_frontend=1
case "$SCOPE" in
    backend)  do_frontend=0;;
    frontend) do_pip=0;;
esac
[[ "${SKIP_PIP:-0}" == "1" ]]      && do_pip=0
[[ "${SKIP_FRONTEND:-0}" == "1" ]] && do_frontend=0

log "upgrade scope=$SCOPE pip=$do_pip frontend=$do_frontend"

# 0) sanity:必须已经 install 过
[[ -f "$UNIT_PATH" ]] || fail "$UNIT_PATH not found — run scripts/install.sh first"
[[ -d .venv ]]        || fail ".venv missing — run scripts/install.sh first"

# 1) 提示 unit 是否需要重装
# 比较"渲染后"的 service 与已装版本(避免占位符永远报 differs)
sed "s/__DUT_USER__/${DUT_USER}/g" deploy/dut-pulse.service > /tmp/dut-pulse.service.rendered
if ! sudo cmp -s /tmp/dut-pulse.service.rendered "$UNIT_PATH"; then
    log "WARN: deploy/dut-pulse.service (rendered) differs from installed unit"
    log "      run scripts/install.sh again to refresh systemd unit"
fi
rm -f /tmp/dut-pulse.service.rendered

# 2) 同步 python 依赖
if [[ "$do_pip" == "1" ]]; then
    log "syncing python deps"
    .venv/bin/pip install -e . --quiet
else
    log "skip pip install"
fi

# 3) 前端
if [[ "$do_frontend" == "1" ]]; then
    log "rebuilding frontend"
    # node_modules 已存在且 package-lock.json 没变 → 跳过 npm 安装(快很多)
    lock_stamp="frontend/node_modules/.dut-pulse-lock-stamp"
    if [[ -d frontend/node_modules ]] && [[ -f "$lock_stamp" ]] \
        && cmp -s frontend/package-lock.json "$lock_stamp"; then
        log "  node_modules up-to-date, skip npm install"
    else
        log "  installing node deps"
        ( cd frontend && npm ci --silent )
        cp frontend/package-lock.json "$lock_stamp"
    fi
    ( cd frontend && npm run build )
    [[ -f frontend/dist/index.html ]] || fail "frontend build produced no dist/index.html"
else
    log "skip frontend build"
    [[ -f frontend/dist/index.html ]] || log "WARN: frontend/dist/index.html missing — first deploy needs SCOPE=full"
fi

# 4) restart
log "restarting $SERVICE_NAME"
need_sudo
sudo systemctl restart "$SERVICE_NAME"

# 5) 自检
if wait_health; then
    log "OK — upgrade healthy"
    systemctl is-active "$SERVICE_NAME"
else
    log "FAIL — service did not become healthy in 10s"
    sudo systemctl status "$SERVICE_NAME" --no-pager || true
    sudo journalctl -u "$SERVICE_NAME" --since '1 min ago' --no-pager | tail -50 || true
    exit 1
fi
