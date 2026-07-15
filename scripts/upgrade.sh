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
#   DUT_PULSE_SECRET_KEY=... 渲染进 systemd Environment(未设则为空)
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/.." && pwd)
# shellcheck source=_lib.sh
source "$HERE/_lib.sh"
# shellcheck source=_migrations.sh
source "$HERE/_migrations.sh"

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

# 清理当前版本明确废弃的代码路径。白名单迁移幂等,不触及 .venv / 数据目录。
cleanup_legacy_paths "$REPO"

# 1) systemd unit —— 变更则就地重装(install.sh 不必重跑;支持 PG/secret key 切换)
need_sudo
set +e
install_unit_if_changed "$REPO"
unit_rc=$?
set -e
case "$unit_rc" in
    0) log "unit reinstalled (daemon-reload done)";;
    1) log "unit unchanged";;
    *) fail "render_unit / install_unit_if_changed failed";;
esac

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
