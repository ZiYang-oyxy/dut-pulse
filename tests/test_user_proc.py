"""user_proc.summarize_user_procs tests — pure function over PsRow list."""

from __future__ import annotations

from backend.parser import PsRow
from backend.user_proc import UserProcSummary, summarize_user_procs


def _row(
    pid: int,
    ppid: int,
    comm: str,
    *,
    tty: str = "?",
    stat: str = "Ss",
    pcpu: float = 0.0,
    rss_kib: int = 4096,
    user: str = "root",
) -> PsRow:
    return PsRow(
        pid=pid,
        ppid=ppid,
        stat=stat,
        tty=tty,
        user=user,
        pcpu=pcpu,
        rss_kib=rss_kib,
        comm=comm,
    )


THR_CPU = 10.0
THR_RSS = 1024.0  # MiB


def _summarize(rows: list[PsRow], tmux: int = 0) -> UserProcSummary:
    return summarize_user_procs(
        rows,
        tmux_session_count=tmux,
        cpu_pct_thr=THR_CPU,
        rss_mib_thr=THR_RSS,
    )


class TestPtsForeground:
    def test_pts_running_make_is_foreground_busy(self) -> None:
        rows = [
            _row(1, 0, "systemd", tty="?"),
            _row(100, 1, "sshd", tty="?"),
            _row(200, 100, "bash", tty="pts/0", stat="Ss"),
            _row(300, 200, "make", tty="pts/0", stat="R+", pcpu=85.0, rss_kib=200_000),
        ]
        s = _summarize(rows)
        assert s.pts_foreground_busy is True
        assert "make" in s.top_cmds

    def test_pts_with_only_shell_is_not_foreground_busy(self) -> None:
        rows = [
            _row(200, 1, "bash", tty="pts/0", stat="Ss+"),
        ]
        s = _summarize(rows)
        assert s.pts_foreground_busy is False


class TestDetachedWorkload:
    def test_detached_tmux_with_heavy_child(self) -> None:
        rows = [
            _row(1, 0, "systemd"),
            _row(50, 1, "tmux: server"),
            _row(60, 50, "bash"),
            _row(70, 60, "stress-ng", pcpu=380.0, rss_kib=512_000),
        ]
        s = _summarize(rows)
        assert s.detached_workload is True
        assert s.user_proc_count >= 3

    def test_below_thresholds_not_detached_workload(self) -> None:
        rows = [
            _row(50, 1, "tmux: server"),
            _row(60, 50, "vim", pcpu=0.5, rss_kib=20_000),
        ]
        s = _summarize(rows)
        assert s.detached_workload is False

    def test_pure_nohup_via_init(self) -> None:
        rows = [
            _row(1, 0, "systemd"),
            _row(99, 1, "long_script", pcpu=200.0, rss_kib=2_000_000),
        ]
        s = _summarize(rows)
        assert s.detached_workload is False
        assert s.user_proc_count == 0


class TestLineageEdgeCases:
    def test_ppid_cycle_does_not_loop(self) -> None:
        rows = [
            _row(10, 11, "a"),
            _row(11, 10, "b"),
        ]
        s = _summarize(rows)
        assert s.user_proc_count == 0

    def test_self_parent(self) -> None:
        rows = [_row(5, 5, "weird")]
        s = _summarize(rows)
        assert s.user_proc_count == 0

    def test_truncated_tmux_comm_matched(self) -> None:
        rows = [
            _row(50, 1, "tmux: serv"),
            _row(60, 50, "make", pcpu=200.0, rss_kib=2_000_000),
        ]
        s = _summarize(rows)
        assert s.detached_workload is True


class TestTopCmds:
    def test_top_cmds_sorted_unique(self) -> None:
        rows = [
            _row(50, 1, "tmux: server"),
            _row(60, 50, "make", pcpu=80.0),
            _row(61, 50, "make", pcpu=70.0),
            _row(62, 50, "gcc", pcpu=60.0),
            _row(63, 50, "ld", pcpu=10.0),
            _row(64, 50, "ld", pcpu=5.0),
        ]
        s = _summarize(rows)
        assert s.top_cmds == ["make", "gcc", "ld"]


class TestTmuxCount:
    def test_session_count_passthrough(self) -> None:
        s = _summarize([], tmux=3)
        assert s.tmux_session_count == 3


class TestCenterSelfProbe:
    """中心机自身 SSH 探测在 DUT 上 fork 出 sshd→bash→ps 子树,全 tty='?',
    不应被识别为 user_proc(spec §8 行 9 — 真机烟测发现的 followup-1)。"""

    def test_center_ssh_no_pts_in_subtree_not_user_proc(self) -> None:
        # 完整还原 host-12 现场:中心机 SSH 进 DUT 跑 ps,
        # 该 sshd 子树全 tty='?',ps 命令瞬时高 cpu。
        rows = [
            _row(1, 0, "systemd", tty="?"),
            _row(2756, 1, "sshd", tty="?"),  # daemon
            _row(14297, 2756, "sshd", tty="?", pcpu=4.0, rss_kib=11_296),  # ssh 连接
            _row(14303, 14297, "bash", tty="?", pcpu=0.0, rss_kib=3_460),
            _row(14304, 14303, "ps", tty="?", stat="R", pcpu=200.0, rss_kib=5_528),
        ]
        s = _summarize(rows)
        assert s.user_proc_count == 0
        assert s.detached_workload is False
        assert s.pts_foreground_busy is False

    def test_real_user_login_via_sshd_with_pts_is_user_proc(self) -> None:
        # 反向:真用户 SSH 登录,sshd 子树里有 pts/0,该子树整体应识别。
        rows = [
            _row(1, 0, "systemd", tty="?"),
            _row(2756, 1, "sshd", tty="?"),
            _row(20000, 2756, "sshd", tty="?"),  # 用户 ssh 入口
            _row(20001, 20000, "bash", tty="pts/0", stat="Ss"),  # pts 在子树里
            _row(20100, 20001, "make", tty="pts/0", stat="R+", pcpu=80.0, rss_kib=200_000),
        ]
        s = _summarize(rows)
        assert s.user_proc_count >= 2
        assert s.pts_foreground_busy is True

    def test_mixed_two_sshd_subtrees(self) -> None:
        # 一棵 sshd 子树是中心机探测(无 pts),一棵是真用户(有 pts)。
        # 只有真用户那棵被算 user_proc。
        rows = [
            _row(1, 0, "systemd", tty="?"),
            _row(2756, 1, "sshd", tty="?"),
            # 中心机探测分支 — 全 tty='?'
            _row(14297, 2756, "sshd", tty="?", pcpu=4.0),
            _row(14303, 14297, "bash", tty="?"),
            _row(14304, 14303, "ps", tty="?", pcpu=200.0),
            # 真用户分支 — 有 pts/0
            _row(20000, 2756, "sshd", tty="?"),
            _row(20001, 20000, "bash", tty="pts/0"),
            _row(20100, 20001, "vim", tty="pts/0", pcpu=2.0),
        ]
        s = _summarize(rows)
        # 真用户分支:sshd(20000) + bash(20001) + vim(20100) = 3
        assert s.user_proc_count == 3
        assert "vim" in s.top_cmds
        # 中心机分支(ps 200%)没被算入 → detached cpu < 阈值
        assert s.detached_workload is False

    def test_ps_command_excluded_even_under_pts(self) -> None:
        # 防御性:即便 ps 命令在 pts 子树下(用户在 shell 里 cat /proc/...),
        # ps 自己作为采样工具仍然瞬时,不计入资源汇总。
        rows = [
            _row(1, 0, "systemd"),
            _row(100, 1, "sshd", tty="?"),
            _row(200, 100, "bash", tty="pts/0", stat="Ss"),
            # 用户没在跑别的,只有我们的 ps 在(瞬时)
            _row(300, 200, "ps", tty="pts/0", stat="R+", pcpu=200.0, rss_kib=5_500),
        ]
        s = _summarize(rows)
        # bash + sshd 仍是 user_proc(谱系 + pts 子树),但 ps 不计入 cpu_sum
        assert s.user_proc_cpu_pct == 0.0  # 不含 ps 的 200%
        assert s.detached_workload is False


class TestNottySsh:
    def test_notty_from_non_ignored_source_is_user_activity(self) -> None:
        rows = [
            _row(1, 0, "systemd"),
            _row(100, 1, "sshd"),
            _row(200, 100, "sshd", user="root"),
            _row(201, 200, "bash", pcpu=0.2),
        ]
        s = summarize_user_procs(
            rows,
            tmux_session_count=0,
            cpu_pct_thr=THR_CPU,
            rss_mib_thr=THR_RSS,
            ssh_sources={200: "192.0.2.9"},
            ignored_ssh_source_ips=set(),
        )
        assert s.user_proc_count == 2
        assert s.notty_session_count == 1
        assert s.notty_top_user == "root"
        assert s.notty_top_user_from == "192.0.2.9"

    def test_notty_from_ignored_source_is_not_user_activity(self) -> None:
        rows = [
            _row(1, 0, "systemd"),
            _row(100, 1, "sshd"),
            _row(200, 100, "sshd", user="root"),
            _row(201, 200, "bash", pcpu=200.0),
        ]
        s = summarize_user_procs(
            rows,
            tmux_session_count=0,
            cpu_pct_thr=THR_CPU,
            rss_mib_thr=THR_RSS,
            ssh_sources={200: "192.0.2.12"},
            ignored_ssh_source_ips={"192.0.2.12"},
        )
        assert s.user_proc_count == 0
        assert s.notty_session_count == 0
        assert s.detached_workload is False

    def test_notty_without_source_mapping_is_not_user_activity(self) -> None:
        rows = [
            _row(1, 0, "systemd"),
            _row(100, 1, "sshd"),
            _row(200, 100, "sshd", user="root"),
            _row(201, 200, "bash", pcpu=200.0),
        ]
        s = _summarize(rows)
        assert s.user_proc_count == 0
        assert s.notty_session_count == 0
