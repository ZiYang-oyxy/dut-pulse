#!/usr/bin/env bash
# DUT Pulse first-time install.
# Idempotent —— 重跑不破坏既有 DB/config,只把代码与依赖同步到当前 checkout。
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/.." && pwd)
# shellcheck source=_lib.sh
source "$HERE/_lib.sh"

require_dut_user
require_cmd python3
require_cmd npm
require_cmd git
require_cmd curl
require_cmd systemctl

# 1) 目录与权限
log "ensuring directories exist"
need_sudo
sudo install -d -o "$DUT_USER" -g "$DUT_USER" -m 0755 "$INSTALL_DIR"
sudo install -d -o "$DUT_USER" -g "$DUT_USER" -m 0750 "$STATE_DIR"

# 2) symlink /opt/dut-pulse → 当前 checkout(便于改源后 systemctl restart 立即生效)
if [[ "$(readlink -f "$INSTALL_DIR" 2>/dev/null || true)" != "$REPO" ]]; then
    if [[ -L "$INSTALL_DIR" || ! -d "$INSTALL_DIR" || -z "$(ls -A "$INSTALL_DIR" 2>/dev/null)" ]]; then
        log "linking $INSTALL_DIR → $REPO"
        sudo rm -rf "$INSTALL_DIR"
        sudo ln -s "$REPO" "$INSTALL_DIR"
    else
        fail "$INSTALL_DIR exists and is not our repo; aborting to avoid clobber"
    fi
fi

# 3) Python venv + 依赖
cd "$REPO"
if [[ ! -d .venv ]]; then
    log "creating .venv"
    python3 -m venv .venv
fi
log "installing python deps"
.venv/bin/pip install --upgrade pip --quiet
.venv/bin/pip install -e . --quiet

# 4) Frontend build
log "building frontend"
( cd frontend && npm ci --silent && npm run build )
[[ -f frontend/dist/index.html ]] || fail "frontend build produced no dist/index.html"

# 5) systemd unit (placeholders __DUT_USER__ / __DUT_PULSE_DSN__ 渲染后安装;secret key 写入 root-only env file)
log "installing systemd unit"
need_sudo
set +e
install_unit_if_changed "$REPO"
unit_rc=$?
set -e
case "$unit_rc" in
    0) log "unit installed (daemon-reload done)";;
    1) log "unit unchanged";;
    *) fail "render_unit / install_unit_if_changed failed";;
esac
sudo systemctl enable "$SERVICE_NAME"
sudo systemctl restart "$SERVICE_NAME"

# 6) 自检
log "waiting for /health"
if wait_health; then
    log "OK — service active, /health 200"
    systemctl is-active "$SERVICE_NAME"
else
    log "FAIL — service did not become healthy in 10s"
    sudo systemctl status "$SERVICE_NAME" --no-pager || true
    sudo journalctl -u "$SERVICE_NAME" --since '1 min ago' --no-pager | tail -50 || true
    exit 1
fi

cat <<EOF

================================================================
DUT Pulse installed & running.

  Web UI:     http://$(hostname -I 2>/dev/null | awk '{print $1}'):28000
  Status:     systemctl status $SERVICE_NAME
  Logs:       journalctl -u $SERVICE_NAME -f
  Backend:    PG (TimescaleDB) — DSN injected via systemd Environment

下一步:
  - 用 CLI 添加主机(DSN 从 systemd unit 注入):
      DSN=\$(systemctl show dut-pulse -p Environment --value | tr ' ' '\\n' | grep ^DUT_PULSE_DSN= | cut -d= -f2-)
      DUT_PULSE_DSN=\$DSN .venv/bin/python -m backend.cli add-host root@1.2.3.4 --hostname X
  - 验收 smoke:bash scripts/smoke_full.sh
================================================================
EOF
