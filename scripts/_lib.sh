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

# Render systemd unit with placeholders replaced. Reads DUT_PULSE_DSN from
# either the environment or REPO/.env.remote (PG_USER/PG_PASSWORD/PG_DB/PG_PORT).
# Reads DUT_PULSE_SECRET_KEY from the environment or REPO/.env.remote, defaulting
# to empty when unset.
# Outputs rendered text to stdout; caller decides what to do (write/diff).
render_unit() {
    local repo="${1:?repo path required}"
    local src="$repo/deploy/dut-pulse.service"
    [[ -f "$src" ]] || { echo "[FAIL] unit template missing: $src" >&2; return 1; }
    : "${DUT_USER:?DUT_USER required to render unit}"

    local dsn="${DUT_PULSE_DSN:-}"
    if [[ -z "$dsn" ]] && [[ -f "$repo/.env.remote" ]]; then
        # 子 shell source,避免污染调用方
        dsn=$(
            # shellcheck disable=SC1090
            source "$repo/.env.remote"
            : "${PG_DB:?PG_DB required}"; : "${PG_USER:?}"; : "${PG_PASSWORD:?}"
            local port="${PG_PORT:-5432}"
            printf 'postgres://%s:%s@127.0.0.1:%s/%s' "$PG_USER" "$PG_PASSWORD" "$port" "$PG_DB"
        )
    fi
    [[ -n "$dsn" ]] || { echo "[FAIL] DUT_PULSE_DSN not set and .env.remote not found" >&2; return 1; }

    local secret_key="${DUT_PULSE_SECRET_KEY:-}"
    if [[ -z "$secret_key" ]] && [[ -f "$repo/.env.remote" ]]; then
        secret_key=$(
            # shellcheck disable=SC1090
            source "$repo/.env.remote"
            printf '%s' "${DUT_PULSE_SECRET_KEY:-}"
        )
    fi

    # sed 把替换值里的 / 和 & 转义掉
    local dsn_escaped secret_key_escaped
    dsn_escaped=$(printf '%s' "$dsn" | sed 's:/:\\/:g; s:&:\\&:g')
    secret_key_escaped=$(printf '%s' "$secret_key" | sed 's:/:\\/:g; s:&:\\&:g')
    sed -e "s/__DUT_USER__/${DUT_USER}/g" \
        -e "s/__DUT_PULSE_DSN__/${dsn_escaped}/g" \
        -e "s/__DUT_PULSE_SECRET_KEY__/${secret_key_escaped}/g" \
        "$src"
}

# Install rendered unit into /etc/systemd/system, daemon-reload, restart.
# Returns 0 if unit changed and was reinstalled, 1 if unchanged (no-op).
install_unit_if_changed() {
    local repo="${1:?repo path required}"
    local rendered=/tmp/dut-pulse.service.rendered.$$
    render_unit "$repo" > "$rendered" || { rm -f "$rendered"; return 2; }
    if sudo cmp -s "$rendered" "$UNIT_PATH" 2>/dev/null; then
        rm -f "$rendered"
        return 1
    fi
    log "unit changed → installing $UNIT_PATH"
    sudo cp "$rendered" "$UNIT_PATH"
    rm -f "$rendered"
    sudo systemctl daemon-reload
    return 0
}

wait_health() {
    local i
    for i in 1 2 3 4 5 6 7 8 9 10; do
        curl_health && return 0
        sleep 1
    done
    return 1
}
