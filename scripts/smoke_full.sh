#!/usr/bin/env bash
# DUT Pulse spec §11 acceptance smoke —— 8 项一把过则视作 V1 达成。
set -uo pipefail   # 注意:不带 -e,要让单 check 失败也继续跑

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/.." && pwd)
cd "$REPO"

# shellcheck source=_smoke_helpers.sh
source "$HERE/_smoke_helpers.sh"

# DB 路径(systemd unit 中的环境变量,本脚本要读出来)
export DUT_PULSE_DB="${DUT_PULSE_DB:-/var/lib/dut-pulse/db.sqlite}"

echo "DUT Pulse acceptance smoke — base=$BASE  db=$DUT_PULSE_DB"
echo "------------------------------------------------------------"

check_1_systemd_active
check_2_summary_200
check_3_summary_total_matches_list
check_4_heatmap_has_transitions
check_5_6_stale_threshold_takes_effect
check_7_unreach_propagates
check_8_pytest_and_clean_tree

echo "------------------------------------------------------------"
echo "PASS=$PASS  FAIL=$FAIL"
[[ $FAIL -eq 0 ]] && exit 0 || exit 1
