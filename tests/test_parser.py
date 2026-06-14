"""Aggregated output splitter tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.parser import (
    BootEntry,
    WhoSummary,
    parse_all,
    parse_cpu_idle_pct,
    parse_df,
    parse_last,
    parse_mem,
    parse_nproc,
    parse_ssh_connections,
    parse_uptime,
    parse_who_w,
    split_aggregated,
)


def test_split_empty_returns_empty_dict() -> None:
    assert split_aggregated("") == {}
    assert split_aggregated("   \n\n  ") == {}


def test_split_standard_eight_sections() -> None:
    raw = """\
===HOST===
lab-host-01
===UPTIME===
 14:28:12 up 50 min,  2 users,  load average: 0.24, 0.23, 0.31
===NPROC===
190
===WHO===
root     pts/0        2026-06-03 14:17 (198.51.100.177)
===W===
root  pts/0  198.51.100.177  14:17  9:43  1.76s  0.00s  jtagd
===DF===
Filesystem     1024-blocks      Used Available Capacity Mounted on
/dev/nvme0n1p2   115343360 101187584   7895680      93% /
===MEM===
              total        used        free      shared  buff/cache   available
Mem:           503Gi        13Gi       484Gi       169Mi       5.0Gi       486Gi
===LAST===
root     pts/0        198.51.100.177    Wed Jun  3 14:17:43 2026   still logged in
===END===
"""
    parts = split_aggregated(raw)
    assert set(parts) == {"HOST", "UPTIME", "NPROC", "WHO", "W", "DF", "MEM", "LAST"}
    assert parts["NPROC"] == "190"
    assert "still logged in" in parts["LAST"]


def test_split_tolerates_missing_section() -> None:
    raw = """\
===HOST===
x
===NPROC===
8
===END===
"""
    parts = split_aggregated(raw)
    assert set(parts) == {"HOST", "NPROC"}
    assert "LAST" not in parts


def test_split_strips_whitespace_around_section_name() -> None:
    raw = """\
===  HOST  ===
x
=== NPROC ===
4
===END===
"""
    parts = split_aggregated(raw)
    assert parts["HOST"] == "x"
    assert parts["NPROC"] == "4"


def test_split_drops_after_end() -> None:
    raw = """\
===HOST===
x
===END===
trailing junk
===WHO===
y
"""
    parts = split_aggregated(raw)
    assert parts == {"HOST": "x"}


@pytest.mark.parametrize(
    "text, expected",
    [
        (" 14:28:12 up 50 min,  2 users,  load average: 0.24, 0.23, 0.31", (0.23, 2)),
        (" 13:00:00 up 5 days, 13:14,  4 users,  load average: 1.00, 0.50, 0.10", (0.50, 4)),
        (" 12:00:00 up 30 min,  1 user,  load average: 0.00, 0.00, 0.00", (0.00, 1)),
        ("", (None, None)),
        ("garbage", (None, None)),
    ],
)
def test_parse_uptime(text: str, expected: tuple[float | None, int | None]) -> None:
    assert parse_uptime(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [("190\n", 190), (" 8 ", 8), ("", None), ("abc", None)],
)
def test_parse_nproc(text: str, expected: int | None) -> None:
    assert parse_nproc(text) == expected


def test_parse_cpu_idle_pct_from_proc_stat_delta() -> None:
    text = "cpu  100 0 100 800 0 0 0 0 0 0\ncpu  110 0 110 870 10 0 0 0 0 0\n"
    assert parse_cpu_idle_pct(text) == 80.0


def test_parse_cpu_idle_pct_rejects_single_snapshot() -> None:
    assert parse_cpu_idle_pct("cpu  100 0 100 800 0 0 0 0 0 0\n") is None


def test_parse_df_picks_rootfs_pct() -> None:
    text = (
        "Filesystem     1024-blocks      Used Available Capacity Mounted on\n"
        "/dev/nvme0n1p2   115343360 101187584   7895680      93% /\n"
    )
    assert parse_df(text) == 93


def test_parse_df_handles_no_root_line() -> None:
    text = "Filesystem  Used  Avail  Capacity  Mounted on\n/dev/sda  1  1  10% /home\n"
    assert parse_df(text) is None


def test_parse_df_empty() -> None:
    assert parse_df("") is None


def test_parse_mem_gi_units() -> None:
    text = (
        "              total        used        free      shared  buff/cache   available\n"
        "Mem:           503Gi        13Gi       484Gi       169Mi       5.0Gi       486Gi\n"
    )
    pct = parse_mem(text)
    assert pct is not None
    assert 2.0 < pct < 3.5


def test_parse_mem_bare_mib() -> None:
    text = "             total       used       free  ...\nMem:        16000      4000      12000\n"
    pct = parse_mem(text)
    assert pct is not None and 24.0 < pct < 26.0


def test_parse_mem_empty_or_garbage() -> None:
    assert parse_mem("") is None
    assert parse_mem("no Mem line here") is None


def test_parse_ssh_connections_maps_sshd_pid_to_peer_ip() -> None:
    text = (
        'ESTAB 0 0 203.0.113.10:22 192.0.2.9:58122 users:(("sshd",pid=200,fd=4))\n'
        'ESTAB 0 0 203.0.113.10:22 192.0.2.12:58123 users:(("sshd",pid=201,fd=4))\n'
    )
    assert parse_ssh_connections(text) == {200: "192.0.2.9", 201: "192.0.2.12"}


def test_parse_ssh_connections_maps_peer_when_ss_omits_state_column() -> None:
    text = (
        '0 0 203.0.113.10:22 192.0.2.9:58122 users:(("sshd",pid=200,fd=4))\n'
        '0 0 203.0.113.10:22 192.0.2.12:58123 users:(("sshd",pid=201,fd=4))\n'
    )
    assert parse_ssh_connections(text) == {200: "192.0.2.9", 201: "192.0.2.12"}


def test_parse_all_sets_notty_activity_from_non_ignored_ssh_source() -> None:
    raw = """\
===HOST===
h
===UPTIME===
 12:00:00 up 1 day,  0 users,  load average: 1.00, 1.00, 1.00
===NPROC===
16
===WHO===
===W===
===LAST===
===PSF===
1 0 Ss ? root 0.0 4096 systemd /sbin/init
100 1 Ss ? root 0.0 11000 sshd sshd: /usr/sbin/sshd -D
200 100 Ss ? root 0.0 12000 sshd sshd: root@notty
201 200 Ss ? root 0.2 5000 bash bash -s
===SSHD_CONN===
ESTAB 0 0 203.0.113.10:22 192.0.2.9:58122 users:(("sshd",pid=200,fd=4))
===END===
"""
    sample = parse_all(raw, ignored_ssh_source_ips={"192.0.2.12"})
    assert sample.notty_session_count == 1
    assert sample.user_proc_count == 2
    assert sample.top_user == "root"
    assert sample.top_user_from == "192.0.2.9"


def test_parse_all_auto_ignores_current_collector_ssh_connection() -> None:
    raw = """\
===HOST===
h
===UPTIME===
 12:00:00 up 1 day,  0 users,  load average: 1.00, 1.00, 1.00
===NPROC===
16
===WHO===
===W===
===LAST===
===PSF===
1 0 Ss ? root 0.0 4096 systemd /sbin/init
100 1 Ss ? root 0.0 11000 sshd sshd: /usr/sbin/sshd -D
200 100 Ss ? root 0.0 12000 sshd sshd: root@notty
201 200 Ss ? root 200.0 5000 ps ps -eo pid
===SSHD_CONN===
ESTAB 0 0 203.0.113.10:22 192.0.2.12:58122 users:(("sshd",pid=200,fd=4))
===SSH_CONNECTION===
192.0.2.12 58122 203.0.113.10 22
===END===
"""
    sample = parse_all(raw)
    assert sample.notty_session_count == 0
    assert sample.user_proc_count == 0


class TestWhoW:
    def test_only_tty_no_pts(self) -> None:
        who = "root     tty2         2026-06-03 13:38 (tty2)\n"
        s = parse_who_w(who, "")
        assert s.active_users == 0
        assert s.min_idle_sec is None
        assert s.top_user is None

    def test_one_pts_with_w_idle(self) -> None:
        who = (
            "root     tty2         2026-06-03 13:38 (tty2)\n"
            "root     pts/0        2026-06-03 14:17 (198.51.100.177)\n"
        )
        w = "root  pts/0  198.51.100.177  14:17  9:43  1.76s  0.00s  jtagd\n"
        s = parse_who_w(who, w)
        assert s.active_users == 1
        assert s.min_idle_sec == 9 * 60 + 43
        assert s.top_user == "root" and s.top_user_from == "198.51.100.177"

    def test_two_pts_picks_smallest_idle(self) -> None:
        who = (
            "alice    pts/0        2026-06-03 10:00 (1.2.3.4)\n"
            "bob      pts/1        2026-06-03 11:00 (5.6.7.8)\n"
        )
        w = (
            "alice  pts/0  1.2.3.4  10:00  3h  0s  0s  vim\n"
            "bob    pts/1  5.6.7.8  11:00  5m  0s  0s  bash\n"
        )
        s = parse_who_w(who, w)
        assert s.active_users == 2
        assert s.top_user == "bob"
        assert s.min_idle_sec is not None and s.min_idle_sec < 600

    def test_w_missing_idle_is_none(self) -> None:
        who = "alice  pts/0  2026-06-03 10:00 (1.2.3.4)\n"
        s = parse_who_w(who, "")
        assert s.active_users == 1
        assert s.min_idle_sec is None
        assert s.top_user == "alice" and s.top_user_from == "1.2.3.4"

    def test_empty_inputs(self) -> None:
        s = parse_who_w("", "")
        assert s == WhoSummary()


class TestLast:
    def test_still_logged_in(self) -> None:
        text = "root     pts/0        198.51.100.177    Wed Jun  3 14:17:43 2026   still logged in\n"
        rows, _ = parse_last(text)
        assert len(rows) == 1
        assert rows[0].logout_ts is None
        assert rows[0].user == "root" and rows[0].tty == "pts/0"
        assert rows[0].from_ip == "198.51.100.177"

    def test_crash(self) -> None:
        text = (
            "root     pts/0        198.51.100.3      "
            "Wed Jun  3 13:15:38 2026 - crash                     (00:22)\n"
        )
        rows, _ = parse_last(text)
        assert rows[0].logout_ts is None

    def test_logout_pair(self) -> None:
        text = (
            "root     pts/1        198.51.100.73      "
            "Wed Jun  3 14:26:34 2026 - Wed Jun  3 14:27:15 2026  (00:00)\n"
        )
        rows, _ = parse_last(text)
        assert len(rows) == 1
        assert rows[0].logout_ts is not None
        assert rows[0].logout_ts > rows[0].login_ts

    def test_skip_reboot_and_tty(self) -> None:
        text = (
            "reboot   system boot  5.15.0           Wed Jun  3 13:37:52 2026   "
            "still running\n"
            "root     tty2         tty2             Wed Jun  3 13:38:08 2026   "
            "still logged in\n"
            "root     pts/0        198.51.100.177    Wed Jun  3 14:17:43 2026   "
            "still logged in\n"
        )
        rows, boots = parse_last(text)
        assert len(rows) == 1
        assert rows[0].tty == "pts/0"
        # reboot line is now captured as a BootEntry
        assert len(boots) == 1

    def test_skip_unparseable_line(self) -> None:
        text = "garbage line\nroot pts/0 1.1.1.1 Wed Jun 3 14:17:43 2026 - still logged in\n"
        rows, _ = parse_last(text)
        assert len(rows) == 1

    def test_wtmp_begins_skipped(self) -> None:
        text = "wtmp begins Wed Apr 29 00:06:56 2026\n"
        sessions, boots = parse_last(text)
        assert sessions == []
        assert boots == []

    def test_parse_last_returns_tuple_logins_and_boots(self) -> None:
        text = (
            "alice    pts/0        192.0.2.1         Sun Jun  1 10:00:00 2026 - Sun Jun  1 11:00:00 2026\n"
            "reboot   system boot  6.1.0-amd64      Sun Jun  1 09:30:00 2026 - still running\n"
            "bob      pts/1        192.0.2.2         Sun Jun  1 12:00:00 2026   still logged in\n"
        )
        sessions, boots = parse_last(text)
        assert [s.user for s in sessions] == ["alice", "bob"]
        assert len(boots) == 1
        assert isinstance(boots[0], BootEntry)
        assert boots[0].boot_ts > 0  # epoch from "Sun Jun  1 09:30:00 2026"

    def test_parse_last_only_reboots(self) -> None:
        text = "reboot   system boot  6.1.0       Sun Jun  1 09:30:00 2026 - still running\n"
        sessions, boots = parse_last(text)
        assert sessions == []
        assert len(boots) == 1

    def test_parse_last_no_reboots_back_compat(self) -> None:
        text = "alice    pts/0   192.0.2.1   Sun Jun  1 10:00:00 2026 - Sun Jun  1 11:00:00 2026\n"
        sessions, boots = parse_last(text)
        assert len(sessions) == 1
        assert boots == []

    def test_parse_last_malformed_reboot_skipped(self) -> None:
        text = "reboot   system boot                                # truncated\n"
        sessions, boots = parse_last(text)
        assert sessions == []
        assert boots == []


FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> str:
    return (FIXTURES / name).read_text()


class TestParseAll:
    def test_busy(self) -> None:
        ps = parse_all(_load("sample_busy.txt"))
        assert ps.errors == []
        assert ps.active_users == 1
        assert ps.load_ratio is not None and ps.load_ratio > 0.5
        assert ps.top_user == "root"
        assert ps.disk_root_pct == 93
        assert len(ps.sessions) == 2

    def test_free(self) -> None:
        ps = parse_all(_load("sample_free.txt"))
        assert ps.active_users == 0
        assert ps.load_ratio is not None and ps.load_ratio < 0.2

    def test_idle_running(self) -> None:
        ps = parse_all(_load("sample_idle_r.txt"))
        assert ps.active_users == 0
        assert ps.load_ratio is not None and ps.load_ratio > 0.5

    def test_unreach_empty_text(self) -> None:
        ps = parse_all("")
        assert "no sections" in ps.errors
        assert ps.load_5m is None and ps.active_users == 0

    def test_partial_missing_last(self) -> None:
        ps = parse_all(_load("sample_partial.txt"))
        assert "missing LAST" in ps.errors
        assert ps.sessions == []
        assert ps.nproc == 4

    def test_raw_excerpt_truncated(self) -> None:
        big = "===HOST===\n" + ("x" * 10000) + "\n===END===\n"
        ps = parse_all(big)
        assert len(ps.raw_excerpt) <= 4096


from backend.parser import (  # noqa: E402
    PsRow,
    parse_ps_forest,
    parse_tmux_list,
)


class TestParsePsForest:
    def test_empty_returns_empty(self) -> None:
        assert parse_ps_forest("") == []
        assert parse_ps_forest("   \n  ") == []

    def test_basic_row(self) -> None:
        text = "  1234   1 S+   pts/0    root      3.5  102400 bash"
        rows = parse_ps_forest(text)
        assert len(rows) == 1
        assert rows[0] == PsRow(
            pid=1234,
            ppid=1,
            stat="S+",
            tty="pts/0",
            user="root",
            pcpu=3.5,
            rss_kib=102400,
            comm="bash",
        )

    def test_tty_question_mark(self) -> None:
        rows = parse_ps_forest("100 1 Ss ? root 0.0 4096 systemd")
        assert rows[0].tty == "?"

    def test_comm_with_truncation(self) -> None:
        rows = parse_ps_forest("500 1 Ss ? root 0.1 8192 tmux: server")
        assert rows[0].comm == "tmux: server"

    def test_skip_malformed_row(self) -> None:
        text = "1234 1 S+ pts/0 root 3.5 1024 bash\nGARBAGE LINE\n2222 1 Ss ? root 0.0 4096 init"
        rows = parse_ps_forest(text)
        assert [r.pid for r in rows] == [1234, 2222]

    def test_skip_non_numeric_pcpu(self) -> None:
        rows = parse_ps_forest("1 1 S+ pts/0 root NaN 1024 bash")
        assert rows == []


class TestParseTmuxList:
    def test_empty(self) -> None:
        assert parse_tmux_list("") == 0
        assert parse_tmux_list("   \n  ") == 0

    def test_tmux_only(self) -> None:
        text = (
            "smoke: 1 windows (created Wed Jun  4 10:00:00 2026)\n"
            "build: 2 windows (created Wed Jun  4 11:00:00 2026)"
        )
        assert parse_tmux_list(text) == 2

    def test_screen_detached(self) -> None:
        text = "\t12345.pts-0.host\t(Detached)"
        assert parse_tmux_list(text) == 1

    def test_mixed(self) -> None:
        text = (
            "smoke: 1 windows (created ...)\n"
            "\t12345.pts-0.host\t(Detached)\n"
            "\t99999.pts-1.host\t(Attached)"
        )
        assert parse_tmux_list(text) == 3


class TestParseAllNewFields:
    def test_psf_section_parsed(self) -> None:
        raw = (
            "===HOST===\nh\n"
            "===UPTIME===\n10:00:00 up 1 min, 0 users, load average: 0.1, 0.1, 0.1\n"
            "===NPROC===\n4\n===WHO===\n===W===\n===DF===\n===MEM===\n===LAST===\n"
            "===PSF===\n"
            "1 0 Ss ? root 0.0 8192 systemd\n"
            "100 1 Ss ? root 0.0 4096 sshd\n"
            "200 100 Ss pts/0 root 0.1 6144 bash\n"
            "300 200 R+ pts/0 root 90.0 200000 stress-ng\n"
            "===TMUX===\n"
            "smoke: 1 windows (created Wed Jun  4 10:00:00 2026)\n"
            "===END===\n"
        )
        ps = parse_all(raw)
        assert ps.user_proc_count >= 2
        assert ps.pts_foreground_busy is True
        assert ps.tmux_session_count == 1
        assert "stress-ng" in ps.top_cmds

    def test_psf_missing_recorded_as_error(self) -> None:
        raw = (
            "===HOST===\nh\n===UPTIME===\n===NPROC===\n===WHO===\n===W===\n"
            "===DF===\n===MEM===\n===LAST===\n===END===\n"
        )
        ps = parse_all(raw)
        assert "missing PSF" in ps.errors
        assert ps.user_proc_count == 0
        assert ps.pts_foreground_busy is False
        assert ps.tmux_session_count == 0
