#!/usr/bin/env bash
# 在中控机上跑: 把当前用户的 ~/.ssh/id_rsa.pub 推到 dut_hosts.txt 中每台 DUT 的目标用户。
#
# 输入: 仓库根 dut_hosts.txt, 每行四列(空白分隔):
#       hostname  ip  user  password
#       # 开头视为注释
# 输出: PASS / FAIL 汇总; 退出码 = 失败台数(0 = 全通)
#
# 幂等: 已分发过的机器 ssh-copy-id -f 不会重复追加(实际会追加, 用 BatchMode 提前探测跳过)。
set -uo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/.." && pwd)
HOSTS_FILE="${HOSTS_FILE:-$REPO/dut_hosts.txt}"
PUBKEY="${PUBKEY:-$HOME/.ssh/id_rsa.pub}"

[[ -f "$HOSTS_FILE" ]] || { echo "[FAIL] $HOSTS_FILE not found" >&2; exit 2; }
[[ -f "$PUBKEY" ]]    || { echo "[FAIL] $PUBKEY not found — generate with ssh-keygen" >&2; exit 2; }

if ! command -v sshpass >/dev/null 2>&1; then
    echo "[INFO] installing sshpass via apt"
    sudo -n apt-get install -y sshpass >/dev/null 2>&1 \
        || { echo "[FAIL] could not install sshpass" >&2; exit 2; }
fi

mkdir -p "$HOME/.ssh"
chmod 700 "$HOME/.ssh"
touch "$HOME/.ssh/known_hosts"

PASS=()
FAIL=()

probe() {
    # 已免密返回 0
    ssh -o BatchMode=yes -o ConnectTimeout=5 \
        -o StrictHostKeyChecking=no -o UserKnownHostsFile="$HOME/.ssh/known_hosts" \
        "$1@$2" true 2>/dev/null
}

push_key() {
    local user="$1" ip="$2" pw="$3"
    sshpass -p "$pw" ssh-copy-id -i "$PUBKEY" \
        -o StrictHostKeyChecking=accept-new \
        -o UserKnownHostsFile="$HOME/.ssh/known_hosts" \
        "$user@$ip" 2>&1
}

while read -r -u 3 hostname ip user pw _rest; do
    [[ -z "${hostname:-}" || "${hostname:0:1}" == "#" ]] && continue
    [[ -z "${ip:-}" || -z "${user:-}" || -z "${pw:-}" ]] && {
        echo "[SKIP] malformed line: $hostname"
        continue
    }
    printf '[%-7s] %s@%s ... ' "$hostname" "$user" "$ip"

    # 清掉旧的 host key, 避免主机重装后冲突
    ssh-keygen -R "$ip" >/dev/null 2>&1 || true

    if probe "$user" "$ip"; then
        echo "ALREADY"
        PASS+=("$hostname")
        continue
    fi

    if ! out=$(push_key "$user" "$ip" "$pw" 2>&1); then
        echo "FAIL (copy)"
        echo "$out" | sed 's/^/    /'
        FAIL+=("$hostname:$ip")
        continue
    fi

    if probe "$user" "$ip"; then
        echo "OK"
        PASS+=("$hostname")
    else
        echo "FAIL (verify)"
        FAIL+=("$hostname:$ip")
    fi
done 3< "$HOSTS_FILE"

echo "------------------------------------------------------------"
echo "PASS (${#PASS[@]}): ${PASS[*]:-none}"
echo "FAIL (${#FAIL[@]}): ${FAIL[*]:-none}"
exit "${#FAIL[@]}"
