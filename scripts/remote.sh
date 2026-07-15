#!/usr/bin/env bash
# Remote ops helper —— 从开发本机操作中控机。
#
# 用法:
#   scripts/remote.sh sync       # 完整: rsync + 远端 upgrade.sh(SCOPE=full) + smoke
#   scripts/remote.sh sync-be    # 快: rsync + SCOPE=backend(跳前端构建) + 跳 smoke
#   scripts/remote.sh sync-fe    # 快: rsync + SCOPE=frontend(跳 pip) + 跳 smoke
#   scripts/remote.sh deploy     # 首次部署: rsync + 远端 install.sh
#   scripts/remote.sh tunnel     # 前台 ssh -N -L $LOCAL_PORT:127.0.0.1:$REMOTE_PORT
#   scripts/remote.sh restart    # 远端 systemctl restart dut-pulse
#   scripts/remote.sh status     # 远端 systemctl status dut-pulse
#   scripts/remote.sh logs       # 远端 journalctl -fu dut-pulse
#   scripts/remote.sh smoke      # 远端 scripts/smoke_full.sh
#   scripts/remote.sh dashboard [args]  # 远端 cli dashboard,参数透传
#   scripts/remote.sh ssh [args] # 直接登录中控机
#
# 环境变量:
#   SKIP_SMOKE=1   即便 sync 也跳过 smoke (sync-be/sync-fe 默认就跳)
#   RUN_SMOKE=1    sync-be/sync-fe 强制跑 smoke
#
# 配置: 仓库根目录 .env.remote (gitignored)
#   REMOTE_HOST=dut-center
#   REMOTE_USER=ops
#   REMOTE_PATH=/home/ops/dut-pulse
#   LOCAL_PORT=28000
#   REMOTE_PORT=28000
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/.." && pwd)

usage() {
    sed -n '2,/^set -/p' "$0" | sed 's/^# \{0,1\}//' | sed '$d'
    exit "${1:-0}"
}

case "${1:-}" in -h|--help|help|"") usage 0;; esac

ENV_FILE="$REPO/.env.remote"
[[ -f "$ENV_FILE" ]] || {
    cat >&2 <<EOF
[FAIL] $ENV_FILE not found.
       创建该文件并填入:
           REMOTE_HOST=<中控机>
           REMOTE_USER=<ssh user>
           REMOTE_PATH=<中控机上仓库路径,如 /home/ops/dut-pulse>
           LOCAL_PORT=28000
           REMOTE_PORT=28000
EOF
    exit 1
}
_DUT_PULSE_SECRET_KEY_FROM_ENV=0
_DUT_PULSE_SECRET_KEY_VALUE=""
if [[ ${DUT_PULSE_SECRET_KEY+x} ]]; then
    _DUT_PULSE_SECRET_KEY_FROM_ENV=1
    _DUT_PULSE_SECRET_KEY_VALUE="$DUT_PULSE_SECRET_KEY"
fi
# shellcheck disable=SC1090
source "$ENV_FILE"
if [[ "$_DUT_PULSE_SECRET_KEY_FROM_ENV" == "1" ]]; then
    DUT_PULSE_SECRET_KEY="$_DUT_PULSE_SECRET_KEY_VALUE"
fi
unset _DUT_PULSE_SECRET_KEY_FROM_ENV _DUT_PULSE_SECRET_KEY_VALUE

: "${REMOTE_HOST:?REMOTE_HOST 未设置}"
: "${REMOTE_USER:?REMOTE_USER 未设置}"
: "${REMOTE_PATH:?REMOTE_PATH 未设置}"
LOCAL_PORT="${LOCAL_PORT:-28000}"
REMOTE_PORT="${REMOTE_PORT:-28000}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:${REMOTE_PORT}/health}"
BASE_URL="${BASE_URL:-http://127.0.0.1:${REMOTE_PORT}}"
SSH_TARGET="$REMOTE_USER@$REMOTE_HOST"

log()  { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }
fail() { printf '[FAIL] %s\n' "$*" >&2; exit 1; }

shell_quote() {
    local value="${1-}"
    [[ "$value" != *$'\n'* && "$value" != *$'\r'* ]] \
        || fail "remote command values must be single-line"
    printf "'%s'" "${value//\'/\'\\\'\'}"
}

cmd_rsync() {
    log "rsync $REPO/ → $SSH_TARGET:$REMOTE_PATH/"
    rsync -avz --delete \
        --exclude='.git/' \
        --exclude='.agents/' \
        --exclude='.venv/' \
        --exclude='node_modules/' \
        --exclude='frontend/node_modules/' \
        --exclude='frontend/dist/' \
        --exclude='frontend/.vite/' \
        --exclude='var/' \
        --exclude='backend/api/' \
        --exclude='*.db' --exclude='*.db-wal' --exclude='*.db-shm' \
        --exclude='*.tsbuildinfo' \
        --exclude='*.egg-info/' \
        --exclude='__pycache__/' \
        --exclude='.pytest_cache/' \
        --exclude='.mypy_cache/' \
        --exclude='.ruff_cache/' \
        --exclude='.DS_Store' \
        --exclude='.env.remote' \
        "$REPO/" "$SSH_TARGET:$REMOTE_PATH/"
}

remote_run() {
    ssh "$SSH_TARGET" "cd $REMOTE_PATH && $*"
}

remote_run_with_secret() {
    local script="${1:?script required}"
    local scope="${2:-}"
    local secret_key="${DUT_PULSE_SECRET_KEY:-}"
    local remote_env="DUT_USER=$(shell_quote "$DUT_USER") HEALTH_URL=$(shell_quote "$HEALTH_URL") BASE_URL=$(shell_quote "$BASE_URL")"
    [[ -z "$scope" ]] || remote_env="$remote_env SCOPE=$(shell_quote "$scope")"
    [[ "$secret_key" != *$'\n'* && "$secret_key" != *$'\r'* ]] \
        || fail "DUT_PULSE_SECRET_KEY must be single-line"
    printf '%s\n' "$secret_key" | ssh "$SSH_TARGET" \
        "IFS= read -r DUT_PULSE_SECRET_KEY; export DUT_PULSE_SECRET_KEY; cd $(shell_quote "$REMOTE_PATH") && $remote_env $(shell_quote "$script")"
}

remote_run_upgrade() {
    local scope="${1:?scope required}"
    remote_run_with_secret "scripts/upgrade.sh" "$scope"
}

remote_run_install() {
    remote_run_with_secret "scripts/install.sh"
}

# 需要 PTY 的子命令(journalctl -f 等交互式输出)
remote_run_tty() {
    ssh -t "$SSH_TARGET" "cd $REMOTE_PATH && $*"
}

# $1=scope (full|backend|frontend), $2=run_smoke (0|1)
_do_sync() {
    local scope="$1" run_smoke="$2"
    : "${DUT_USER:?DUT_USER 未设置 — 请在 .env.remote 里加 DUT_USER=<部署账户>}"
    cmd_rsync
    log "running upgrade.sh on $REMOTE_HOST (SCOPE=$scope, DUT_USER=$DUT_USER)"
    remote_run_upgrade "$scope"
    if [[ "$run_smoke" != "1" ]]; then
        log "skip smoke_full.sh (set RUN_SMOKE=1 to force)"
        log "sync OK"
        return 0
    fi
    log "running smoke_full.sh on $REMOTE_HOST"
    if remote_run "HEALTH_URL=$(shell_quote "$HEALTH_URL") BASE_URL=$(shell_quote "$BASE_URL") scripts/smoke_full.sh"; then
        log "sync + smoke OK"
    else
        log "WARN: smoke had failures (服务可能仍 healthy,见上方日志)"
        log "      复跑只验收: scripts/remote.sh smoke"
        log "      跳过 smoke:  SKIP_SMOKE=1 scripts/remote.sh sync"
        return 1
    fi
}

cmd_sync() {
    local run_smoke=1
    [[ "${SKIP_SMOKE:-0}" == "1" ]] && run_smoke=0
    _do_sync full "$run_smoke"
}

cmd_sync_be() {
    local run_smoke=0
    [[ "${RUN_SMOKE:-0}" == "1" ]] && run_smoke=1
    _do_sync backend "$run_smoke"
}

cmd_sync_fe() {
    local run_smoke=0
    [[ "${RUN_SMOKE:-0}" == "1" ]] && run_smoke=1
    _do_sync frontend "$run_smoke"
}

cmd_deploy() {
    : "${DUT_USER:?DUT_USER 未设置 — 请在 .env.remote 里加 DUT_USER=<部署账户>}"
    cmd_rsync
    log "running install.sh on $REMOTE_HOST (DUT_USER=$DUT_USER)"
    remote_run_install
    log "deploy done"
}

cmd_tunnel() {
    log "tunnel: localhost:$LOCAL_PORT → $SSH_TARGET:127.0.0.1:$REMOTE_PORT"
    log "open http://localhost:$LOCAL_PORT in browser; Ctrl+C to close"
    exec ssh -N -L "$LOCAL_PORT:127.0.0.1:$REMOTE_PORT" "$SSH_TARGET"
}

cmd_restart() {
    remote_run "sudo systemctl restart dut-pulse && systemctl is-active dut-pulse"
}
cmd_status()  { remote_run "systemctl status dut-pulse --no-pager"; }
cmd_logs()    { remote_run_tty "sudo journalctl -fu dut-pulse"; }
cmd_smoke()   { remote_run "HEALTH_URL=$(shell_quote "$HEALTH_URL") BASE_URL=$(shell_quote "$BASE_URL") scripts/smoke_full.sh"; }
cmd_ssh()     { exec ssh "$SSH_TARGET" "$@"; }

# 远端跑 backend.cli dashboard;参数透传(用 printf %q 安全转义,
# 防止空格 / 引号被 shell 二次解释)。
# DSN 从 systemd unit 的 Environment 里捞出来,与生产服务一致。
cmd_dashboard() {
    local args=""
    for a in "$@"; do args+=" $(printf '%q' "$a")"; done
    # -t 让远端拿到 PTY → cli 内 isatty() 返回 true → 自动彩色输出。
    ssh -t "$SSH_TARGET" "cd $REMOTE_PATH && \
        DUT_PULSE_DSN=\$(systemctl show dut-pulse -p Environment --value | tr ' ' '\n' | grep ^DUT_PULSE_DSN= | cut -d= -f2-) \
        .venv/bin/python -m backend.cli dashboard${args}"
}

case "${1:-}" in
    sync)    shift; cmd_sync "$@";;
    sync-be) shift; cmd_sync_be "$@";;
    sync-fe) shift; cmd_sync_fe "$@";;
    deploy)  shift; cmd_deploy "$@";;
    tunnel)  shift; cmd_tunnel "$@";;
    restart) shift; cmd_restart "$@";;
    status)  shift; cmd_status "$@";;
    logs)    shift; cmd_logs "$@";;
    smoke)     shift; cmd_smoke "$@";;
    dashboard) shift; cmd_dashboard "$@";;
    ssh)       shift; cmd_ssh "$@";;
    *) printf '[FAIL] unknown subcommand: %s\n\n' "$1" >&2; usage 1;;
esac
