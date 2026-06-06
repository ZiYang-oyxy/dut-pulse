#!/usr/bin/env bash
# DUT Pulse acceptance smoke —— 7 项一把过则视作生产健康。
# 纯生产验收:服务在真实数据上各 endpoint 行为正确。pytest 是开发机的事,
# 不在这里跑(生产 venv 不装 dev 依赖)。
set -uo pipefail   # 不带 -e,要让单 check 失败也继续跑

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/.." && pwd)
cd "$REPO"

# shellcheck source=_smoke_helpers.sh
source "$HERE/_smoke_helpers.sh"

# 从 systemd unit 抓 DSN(check_7 的 inline python 要用)
if [[ -z "${DUT_PULSE_DSN:-}" ]]; then
    DUT_PULSE_DSN=$(systemctl show dut-pulse -p Environment --value 2>/dev/null \
        | tr ' ' '\n' | grep ^DUT_PULSE_DSN= | cut -d= -f2-)
    export DUT_PULSE_DSN
fi

echo "DUT Pulse acceptance smoke — base=$BASE  backend=PG"
echo "------------------------------------------------------------"

check_1_systemd_active
check_2_summary_200
check_3_summary_total_matches_list
check_4_heatmap_has_transitions
check_5_6_stale_threshold_takes_effect
check_7_unreach_propagates

echo "------------------------------------------------------------"
echo "PASS=$PASS  FAIL=$FAIL"
[[ $FAIL -eq 0 ]] && exit 0 || exit 1
