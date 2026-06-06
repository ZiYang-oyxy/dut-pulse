#!/usr/bin/env bash
# DUT Pulse uninstall —— 默认保留 /var/lib/dut-pulse 的 DB。
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=_lib.sh
source "$HERE/_lib.sh"

PURGE=false
KEEP_SYMLINK=false
for arg in "$@"; do
    case "$arg" in
        --purge)         PURGE=true ;;
        --keep-symlink)  KEEP_SYMLINK=true ;;
        -h|--help)
            cat <<EOF
Usage: uninstall.sh [--purge] [--keep-symlink]
  --purge          也删除 $STATE_DIR(本地缓存/dump 目录),不可恢复;PG 数据另由 scripts/pg.sh purge 处理
  --keep-symlink   保留 $INSTALL_DIR symlink
EOF
            exit 0
            ;;
        *) fail "unknown flag: $arg" ;;
    esac
done

need_sudo

# 1) 停服务
if systemctl list-unit-files | grep -q "^${SERVICE_NAME}.service"; then
    log "stopping $SERVICE_NAME"
    sudo systemctl disable --now "$SERVICE_NAME" || true
else
    log "service $SERVICE_NAME not installed — skip"
fi

# 2) 删 unit
if [[ -f "$UNIT_PATH" ]]; then
    log "removing $UNIT_PATH"
    sudo rm -f "$UNIT_PATH"
    sudo systemctl daemon-reload
fi

# 3) 删 /opt symlink
if [[ "$KEEP_SYMLINK" != "true" ]]; then
    if [[ -L "$INSTALL_DIR" ]]; then
        log "removing symlink $INSTALL_DIR"
        sudo rm -f "$INSTALL_DIR"
    elif [[ -d "$INSTALL_DIR" ]]; then
        log "WARN: $INSTALL_DIR is a real dir not a symlink; leaving it alone"
    fi
fi

# 4) state dir
if [[ "$PURGE" == "true" ]]; then
    if [[ -d "$STATE_DIR" ]]; then
        log "PURGE: removing $STATE_DIR"
        sudo rm -rf "$STATE_DIR"
    fi
else
    log "preserved $STATE_DIR (use --purge to delete)"
fi

log "uninstall done"
