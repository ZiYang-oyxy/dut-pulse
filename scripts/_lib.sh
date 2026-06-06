#!/usr/bin/env bash
# Shared helpers — sourced by install.sh / upgrade.sh / uninstall.sh / smoke.
# 不要直接执行此文件。
set -euo pipefail

INSTALL_DIR="${INSTALL_DIR:-/opt/dut-pulse}"
STATE_DIR="${STATE_DIR:-/var/lib/dut-pulse}"
SERVICE_NAME="dut-pulse"
UNIT_PATH="/etc/systemd/system/${SERVICE_NAME}.service"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:28000/health}"

log()  { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }
fail() { printf '[FAIL] %s\n' "$*" >&2; exit 1; }

# 仅 install.sh / upgrade.sh 写入 systemd unit 时需要,smoke / status / log 不需要。
require_dut_user() {
    : "${DUT_USER:?must set DUT_USER (e.g. export DUT_USER=youruser)}"
}

require_cmd() {
    command -v "$1" >/dev/null 2>&1 || fail "missing command: $1"
}

need_sudo() {
    [[ $EUID -eq 0 ]] && return 0
    command -v sudo >/dev/null 2>&1 || fail "this step needs root or sudo"
    sudo -n true 2>/dev/null || fail "passwordless sudo required"
}

curl_health() {
    curl -sf --max-time 5 "$HEALTH_URL" >/dev/null
}

wait_health() {
    local i
    for i in 1 2 3 4 5 6 7 8 9 10; do
        curl_health && return 0
        sleep 1
    done
    return 1
}
