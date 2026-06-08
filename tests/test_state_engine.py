"""state_engine.decide_state tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from backend.parser import ParsedSample, parse_all
from backend.state_engine import decide_state

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> str:
    return (FIXTURES / name).read_text()


CONFIG: dict[str, Any] = {
    "load_busy_thr": 0.5,
    "active_idle_min": 30,
    "stale_days": 7,
}


def _ps(**over: Any) -> ParsedSample:
    base: dict[str, Any] = dict(
        hostname="h",
        load_5m=1.0,
        nproc=10,
        load_ratio=0.1,
        disk_root_pct=20,
        mem_used_pct=30.0,
        active_users=0,
        min_idle_sec=None,
        top_user=None,
        top_user_from=None,
        sessions=[],
        raw_excerpt="",
        errors=[],
        user_proc_count=0,
        user_proc_cpu_pct=0.0,
        user_proc_rss_mib=0.0,
        pts_foreground_busy=False,
        detached_workload=False,
        top_cmds=[],
        tmux_session_count=0,
        notty_session_count=0,
    )
    base.update(over)
    # 便利:测试若只传 load_ratio,自动反推 load_5m,使新双段阈值
    # max(load_busy_min, load_busy_thr * nproc) 也能正确判定。
    if (
        "load_ratio" in over
        and "load_5m" not in over
        and over["load_ratio"] is not None
        and base["nproc"]
    ):
        base["load_5m"] = over["load_ratio"] * base["nproc"]
    return ParsedSample(**base)


def test_busy() -> None:
    ps = _ps(active_users=1, min_idle_sec=300, load_ratio=0.8)
    d = decide_state(ps, config=CONFIG, last_login_ts=None, now=10_000)
    assert d.state == "BUSY"
    assert d.stale is False


def test_occupied() -> None:
    ps = _ps(active_users=2, min_idle_sec=60, load_ratio=0.1)
    d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
    assert d.state == "OCCUPIED"


def test_idle_running() -> None:
    ps = _ps(active_users=0, load_ratio=0.9)
    d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
    assert d.state == "IDLE_R"


def test_free() -> None:
    ps = _ps(active_users=0, load_ratio=0.05)
    d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
    assert d.state == "FREE"


def test_unreach() -> None:
    ps = _ps()
    d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0, reachable=False)
    assert d.state == "UNREACH"


def test_authfail_takes_precedence_over_unreach() -> None:
    # 鉴权失败时 reachable 也是 False(SSH 通但登录被拒),需先于 UNREACH 判定。
    ps = _ps()
    d = decide_state(
        ps, config=CONFIG, last_login_ts=None, now=0,
        reachable=False, auth_failed=True,
    )
    assert d.state == "AUTHFAIL"
    assert any("AUTHFAIL" in r for r in d.reasons)


def test_stale_true_after_threshold() -> None:
    ps = _ps(active_users=0, load_ratio=0.0)
    now = 30 * 86400
    d = decide_state(ps, config=CONFIG, last_login_ts=now - 8 * 86400, now=now)
    assert d.stale is True
    assert d.state == "FREE"


def test_stale_independent_of_unreach() -> None:
    ps = _ps()
    now = 100 * 86400
    d = decide_state(ps, config=CONFIG, last_login_ts=now - 30 * 86400, now=now, reachable=False)
    assert d.state == "UNREACH"
    assert d.stale is True


def test_not_stale_when_no_login_record() -> None:
    ps = _ps(active_users=0, load_ratio=0.0)
    d = decide_state(ps, config=CONFIG, last_login_ts=None, now=10**9)
    assert d.stale is False


def test_idle_too_long_collapses_to_idle_r() -> None:
    ps = _ps(active_users=1, min_idle_sec=33 * 60, load_ratio=0.9)
    d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
    assert d.state == "IDLE_R"


def test_idle_too_long_collapses_to_free() -> None:
    ps = _ps(active_users=1, min_idle_sec=2 * 3600, load_ratio=0.0)
    d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
    assert d.state == "FREE"


def test_busy_threshold_inclusive() -> None:
    ps = _ps(active_users=1, min_idle_sec=10, load_ratio=0.5)
    d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
    assert d.state == "BUSY"


def test_just_below_threshold() -> None:
    ps = _ps(active_users=1, min_idle_sec=10, load_ratio=0.4999)
    d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
    assert d.state == "OCCUPIED"


def test_load_missing_but_user_present_is_occupied() -> None:
    ps = _ps(active_users=1, min_idle_sec=60, load_ratio=None)
    d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
    assert d.state == "OCCUPIED"


def test_no_signals_at_all_is_unreach() -> None:
    ps = _ps(active_users=0, load_ratio=None, errors=[])
    d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0, reachable=True)
    assert d.state == "UNREACH"


def test_config_busy_thr_override() -> None:
    cfg = {**CONFIG, "load_busy_thr": 0.9}
    ps = _ps(active_users=1, min_idle_sec=60, load_ratio=0.7)
    d = decide_state(ps, config=cfg, last_login_ts=None, now=0)
    assert d.state == "OCCUPIED"


@pytest.mark.parametrize("days,expected", [(0, False), (6, False), (7, False), (8, True)])
def test_stale_threshold_boundary(days: int, expected: bool) -> None:
    ps = _ps(active_users=0, load_ratio=0.0)
    now = 100 * 86400
    d = decide_state(ps, config=CONFIG, last_login_ts=now - days * 86400, now=now)
    assert d.stale is expected


class TestEndToEnd:
    def test_busy_fixture(self) -> None:
        ps = parse_all(_load("sample_busy.txt"))
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=10**9)
        assert d.state == "BUSY"

    def test_free_fixture(self) -> None:
        ps = parse_all(_load("sample_free.txt"))
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=10**9)
        assert d.state == "FREE"

    def test_idle_r_fixture(self) -> None:
        ps = parse_all(_load("sample_idle_r.txt"))
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=10**9)
        assert d.state == "IDLE_R"

    def test_unreach_fixture(self) -> None:
        ps = parse_all(_load("sample_unreach.txt"))
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=10**9, reachable=False)
        assert d.state == "UNREACH"

    def test_partial_fixture_is_occupied(self) -> None:
        ps = parse_all(_load("sample_partial.txt"))
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=10**9)
        assert d.state == "OCCUPIED"


class TestTruthTableSpec8:
    """spec §8 真值表 9 行,逐行独立用例,reasons 校验关键短语。"""

    def test_pts_active_load_high_busy(self) -> None:
        ps = _ps(active_users=1, min_idle_sec=300, load_ratio=0.8)
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
        assert d.state == "BUSY"
        assert any("active pts user" in r for r in d.reasons)

    def test_pts_active_load_low_occupied(self) -> None:
        ps = _ps(active_users=1, min_idle_sec=60, load_ratio=0.1)
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
        assert d.state == "OCCUPIED"

    def test_pts_idle_long_but_make_running_busy(self) -> None:
        ps = _ps(
            active_users=1,
            min_idle_sec=2 * 3600,
            load_ratio=0.7,
            user_proc_count=3,
            user_proc_cpu_pct=85.0,
            pts_foreground_busy=True,
            top_cmds=["make"],
        )
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
        assert d.state == "BUSY"
        assert any("pts running make" in r for r in d.reasons)

    def test_detached_tmux_high_load_busy(self) -> None:
        ps = _ps(
            active_users=0,
            load_ratio=0.9,
            user_proc_count=4,
            user_proc_cpu_pct=380.0,
            user_proc_rss_mib=4096.0,
            detached_workload=True,
            tmux_session_count=1,
            top_cmds=["stress-ng"],
        )
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
        assert d.state == "BUSY"
        assert any("detached workload" in r for r in d.reasons)

    def test_detached_tmux_load_climbing_occupied(self) -> None:
        ps = _ps(
            active_users=0,
            load_ratio=0.1,
            user_proc_count=2,
            user_proc_cpu_pct=20.0,
            user_proc_rss_mib=200.0,
            detached_workload=True,
            tmux_session_count=1,
        )
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
        assert d.state == "OCCUPIED"

    def test_pure_nohup_high_load_idle_r(self) -> None:
        ps = _ps(active_users=0, load_ratio=0.9, user_proc_count=0)
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
        assert d.state == "IDLE_R"

    def test_nohup_via_sshd_high_load_busy(self) -> None:
        ps = _ps(
            active_users=0,
            load_ratio=0.9,
            user_proc_count=1,
            user_proc_cpu_pct=200.0,
            detached_workload=True,
        )
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
        assert d.state == "BUSY"

    def test_system_cron_load_high_idle_r(self) -> None:
        ps = _ps(active_users=0, load_ratio=0.9)
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
        assert d.state == "IDLE_R"

    def test_truly_idle_free(self) -> None:
        ps = _ps(active_users=0, load_ratio=0.01)
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
        assert d.state == "FREE"

    def test_center_ssh_self_probe_free(self) -> None:
        ps = _ps(
            active_users=0,
            load_ratio=0.05,
            user_proc_count=1,
            user_proc_cpu_pct=0.1,
            user_proc_rss_mib=4.0,
            detached_workload=False,
            tmux_session_count=0,
        )
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
        assert d.state == "FREE"

    def test_notty_ssh_low_load_occupied(self) -> None:
        ps = _ps(active_users=0, load_ratio=0.1, notty_session_count=1)
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
        assert d.state == "OCCUPIED"
        assert any("notty ssh" in r for r in d.reasons)

    def test_notty_ssh_high_load_busy(self) -> None:
        ps = _ps(active_users=0, load_ratio=0.9, notty_session_count=1)
        d = decide_state(ps, config=CONFIG, last_login_ts=None, now=0)
        assert d.state == "BUSY"


class TestBusyThresholdDualSegment:
    """B1: load_5m ≥ max(load_busy_min, load_busy_thr * nproc)。

    覆盖 spec/followup-2 设计:小核机靠 min 触发,大核机按比例触发。
    """

    DEFAULT_CFG = {
        "load_busy_thr": 0.1,
        "load_busy_min": 4.0,
        "active_idle_min": 30,
        "stale_days": 7,
    }

    def _decide(self, **over: Any):
        ps = _ps(**over)
        return decide_state(ps, config=self.DEFAULT_CFG, last_login_ts=None, now=0)

    def test_small_machine_min_floor_triggers(self) -> None:
        # 8 核机:max(4, 0.8) = 4 → load_5m=4 ✓ → BUSY
        d = self._decide(active_users=1, min_idle_sec=10, load_5m=4.0, nproc=8)
        assert d.state == "BUSY"

    def test_small_machine_below_min_floor(self) -> None:
        # 8 核机:max(4, 0.8) = 4 → load_5m=3.5 < 4 → OCCUPIED
        d = self._decide(active_users=1, min_idle_sec=10, load_5m=3.5, nproc=8)
        assert d.state == "OCCUPIED"

    def test_large_machine_ratio_triggers(self) -> None:
        # 192 核机:max(4, 19.2) = 19.2 → load_5m=20 ≥ 19.2 → BUSY
        d = self._decide(active_users=1, min_idle_sec=10, load_5m=20.0, nproc=192)
        assert d.state == "BUSY"

    def test_large_machine_below_ratio(self) -> None:
        # 192 核机:max(4, 19.2) = 19.2 → load_5m=15 < 19.2 → OCCUPIED
        d = self._decide(active_users=1, min_idle_sec=10, load_5m=15.0, nproc=192)
        assert d.state == "OCCUPIED"

    def test_large_machine_old_192core_realistic(self) -> None:
        # 真实场景:192 核机器跑 4 个 burner ≈ load 4 → 不应触发 BUSY
        d = self._decide(active_users=1, min_idle_sec=10, load_5m=4.0, nproc=192)
        assert d.state == "OCCUPIED"

    def test_large_machine_loaded_correctly(self) -> None:
        # 真实场景:192 核机器跑 30 个 burner ≈ load 30 → BUSY
        d = self._decide(active_users=1, min_idle_sec=10, load_5m=30.0, nproc=192)
        assert d.state == "BUSY"

    def test_no_users_high_load_idle_r(self) -> None:
        # 192 核 + load 大 + 无 user(系统任务)→ IDLE_R
        d = self._decide(active_users=0, load_5m=50.0, nproc=192)
        assert d.state == "IDLE_R"

    def test_nproc_missing_fallback_to_ratio(self) -> None:
        # nproc 缺失退化:load_ratio ≥ thr 时仍能 has_load
        ps = _ps(active_users=1, min_idle_sec=10, load_5m=None, nproc=None, load_ratio=0.3)
        d = decide_state(ps, config=self.DEFAULT_CFG, last_login_ts=None, now=0)
        assert d.state == "BUSY"

    def test_custom_min_override(self) -> None:
        # 自定义 min=10:8 核机 max(10, 0.8) = 10 → load_5m=8 < 10 → OCCUPIED
        cfg = {**self.DEFAULT_CFG, "load_busy_min": 10.0}
        ps = _ps(active_users=1, min_idle_sec=10, load_5m=8.0, nproc=8)
        d = decide_state(ps, config=cfg, last_login_ts=None, now=0)
        assert d.state == "OCCUPIED"
