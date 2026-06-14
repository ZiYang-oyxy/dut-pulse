"""DUT command-output parser — pure functions, no IO.

The collector runs ONE aggregated SSH command on the DUT (see spec §4.3) that
emits sections delimited by `===HEADER===`. We slice that text into a
`dict[str, str]`, then per-section parsers turn each chunk into structured
fields. Failure in any section sets the corresponding fields to None and
appends a short message to `errors`.
"""

from __future__ import annotations

import re
import time as _time
from dataclasses import dataclass, field
from typing import Any, Final

_SECTION_HEAD: Final[re.Pattern[str]] = re.compile(
    r"^===\s*([A-Z_]+)\s*===\s*$",
    re.MULTILINE,
)


def split_aggregated(text: str) -> dict[str, str]:
    """Split an aggregated DUT output into a {section_name: body} dict.

    Sections without a name (only delimiter) are skipped. Whitespace around
    the section name is tolerated. Anything after `===END===` is discarded.
    """
    if not text or not text.strip():
        return {}

    matches = list(_SECTION_HEAD.finditer(text))
    if not matches:
        return {}

    out: dict[str, str] = {}
    for i, m in enumerate(matches):
        name = m.group(1)
        if name == "END":
            break
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[start:end].strip("\n")
        out[name] = body
    return out


_UPTIME_RE: Final[re.Pattern[str]] = re.compile(
    r"(?P<users>\d+)\s+users?,\s+load average:\s*"
    r"(?P<l1>[0-9.]+),\s*(?P<l5>[0-9.]+),\s*(?P<l15>[0-9.]+)"
)


def parse_uptime(text: str) -> tuple[float | None, int | None]:
    """Returns (load_5m, users_from_uptime_line). Best-effort, never raises."""
    if not text:
        return (None, None)
    m = _UPTIME_RE.search(text)
    if not m:
        return (None, None)
    try:
        return float(m.group("l5")), int(m.group("users"))
    except (ValueError, TypeError):
        return (None, None)


def parse_nproc(text: str) -> int | None:
    if not text:
        return None
    s = text.strip().splitlines()[0].strip()
    return int(s) if s.isdigit() else None


def _parse_proc_stat_cpu(text: str) -> tuple[float, float] | None:
    for line in (text or "").splitlines():
        parts = line.split()
        if not parts or parts[0] != "cpu" or len(parts) < 5:
            continue
        try:
            values = [float(p) for p in parts[1:]]
        except ValueError:
            return None
        total = sum(values)
        idle = values[3] + (values[4] if len(values) > 4 else 0.0)
        return (idle, total)
    return None


def parse_cpu_idle_pct(text: str) -> float | None:
    """Parse two `/proc/stat` cpu lines and return idle percentage for the interval."""
    if not text:
        return None
    snapshots: list[tuple[float, float]] = []
    for line in text.splitlines():
        if not line.startswith("cpu "):
            continue
        snap = _parse_proc_stat_cpu(line)
        if snap is not None:
            snapshots.append(snap)
        if len(snapshots) == 2:
            break
    if len(snapshots) < 2:
        return None
    idle0, total0 = snapshots[0]
    idle1, total1 = snapshots[1]
    total_delta = total1 - total0
    if total_delta <= 0:
        return None
    idle_delta = max(0.0, idle1 - idle0)
    return round(max(0.0, min(100.0, idle_delta / total_delta * 100.0)), 2)


_DF_PCT_RE: Final[re.Pattern[str]] = re.compile(r"(\d+)%")


def parse_df(text: str) -> int | None:
    """Pull the rootfs use-percentage from `df -P /` output."""
    if not text:
        return None
    for line in reversed(text.splitlines()):
        if " / " not in line and not line.endswith(" /"):
            continue
        m = _DF_PCT_RE.search(line)
        if m:
            try:
                return int(m.group(1))
            except ValueError:
                return None
    return None


_MEM_NUM_RE: Final[re.Pattern[str]] = re.compile(r"([0-9]+(?:\.[0-9]+)?)")


def _to_mib(token: str) -> float | None:
    """Accept '503Gi' / '484Mi' / '12345' (bytes-as-MiB from `free -m`)."""
    token = token.strip()
    if not token:
        return None
    m = _MEM_NUM_RE.match(token)
    if not m:
        return None
    n = float(m.group(1))
    if token.endswith(("Gi", "G")):
        return n * 1024
    if token.endswith(("Ti", "T")):
        return n * 1024 * 1024
    if token.endswith(("Mi", "M", "MB")):
        return n
    if token.endswith(("Ki", "K")):
        return n / 1024
    return n


def parse_mem(text: str) -> float | None:
    """Returns used/total percentage (0..100) parsed from `free -m | head -2`."""
    if not text:
        return None
    for line in text.splitlines():
        s = line.strip()
        if not s.lower().startswith("mem:"):
            continue
        parts = s.split()
        if len(parts) < 3:
            return None
        total = _to_mib(parts[1])
        used = _to_mib(parts[2])
        if total is None or used is None or total <= 0:
            return None
        return round(used / total * 100, 2)
    return None


@dataclass(slots=True)
class PtsSession:
    user: str
    tty: str
    from_ip: str | None
    idle_sec: int | None
    login_ts: int | None  # epoch; None if not derivable


@dataclass(slots=True)
class WhoSummary:
    pts_sessions: list[PtsSession] = field(default_factory=list)
    min_idle_sec: int | None = None
    top_user: str | None = None
    top_user_from: str | None = None

    @property
    def active_users(self) -> int:
        return len(self.pts_sessions)


_WHO_LINE_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?P<user>\S+)\s+(?P<tty>\S+)\s+"
    r"(?P<date>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})"
    r"(?:\s+\((?P<from>[^)]+)\))?"
)

_W_LINE_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?P<user>\S+)\s+(?P<tty>\S+)\s+"
    r"(?P<from>\S+)\s+\S+\s+"
    r"(?P<idle>\S+)"
)


def _parse_idle_to_seconds(token: str) -> int | None:
    """w(1) IDLE column. Forms: '1.76s', '9:43', '50:19', '2:03m', '5days'."""
    token = token.strip()
    if not token or token == "-":
        return None
    if token.endswith("s") and token[:-1].replace(".", "").isdigit():
        try:
            return int(float(token[:-1]))
        except ValueError:
            return None
    if token.endswith("m") and ":" in token:
        body = token[:-1]
        try:
            h, mn = body.split(":")
            return int(h) * 3600 + int(mn) * 60
        except ValueError:
            return None
    if token.endswith("days"):
        try:
            return int(token[:-4]) * 86400
        except ValueError:
            return None
    if ":" in token:
        try:
            a, b = token.split(":")
            ai, bi = int(a), int(b)
        except ValueError:
            return None
        if ai > 59:
            return ai * 3600 + bi * 60
        return ai * 60 + bi
    if token.endswith("m") and token[:-1].isdigit():
        return int(token[:-1]) * 60
    if token.endswith("h") and token[:-1].isdigit():
        return int(token[:-1]) * 3600
    if token.endswith("d") and token[:-1].isdigit():
        return int(token[:-1]) * 86400
    if token.isdigit():
        return int(token)
    return None


def parse_who_w(who_text: str, w_text: str) -> WhoSummary:
    summary = WhoSummary()

    who_index: dict[tuple[str, str], dict[str, Any]] = {}
    for line in (who_text or "").splitlines():
        m = _WHO_LINE_RE.match(line)
        if not m:
            continue
        tty = m.group("tty")
        if not tty.startswith("pts"):
            continue
        who_index[(m.group("user"), tty)] = {
            "from": m.group("from"),
            "date": m.group("date"),
        }

    w_index: dict[tuple[str, str], dict[str, Any]] = {}
    for line in (w_text or "").splitlines():
        m = _W_LINE_RE.match(line)
        if not m:
            continue
        tty = m.group("tty")
        if not tty.startswith("pts"):
            continue
        w_index[(m.group("user"), tty)] = {
            "from": m.group("from"),
            "idle_sec": _parse_idle_to_seconds(m.group("idle")),
        }

    keys = set(who_index) | set(w_index)
    for user, tty in keys:
        wi = w_index.get((user, tty), {})
        oi = who_index.get((user, tty), {})
        summary.pts_sessions.append(
            PtsSession(
                user=user,
                tty=tty,
                from_ip=wi.get("from") or oi.get("from"),
                idle_sec=wi.get("idle_sec"),
                login_ts=None,
            )
        )

    if summary.pts_sessions:
        idles = [s.idle_sec for s in summary.pts_sessions if s.idle_sec is not None]
        summary.min_idle_sec = min(idles) if idles else None
        ranked = sorted(
            summary.pts_sessions,
            key=lambda s: s.idle_sec if s.idle_sec is not None else 10**9,
        )
        top = ranked[0]
        summary.top_user = top.user
        summary.top_user_from = top.from_ip

    return summary


@dataclass(slots=True)
class LastEntry:
    user: str
    tty: str
    from_ip: str | None
    login_ts: int
    logout_ts: int | None


@dataclass(slots=True)
class BootEntry:
    boot_ts: int


_LAST_LINE_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?P<user>\S+)\s+(?P<tty>\S+)\s+(?P<from>\S+)\s+"
    r"(?P<login>\w{3}\s+\w{3}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}\s+\d{4})\s+(?:-\s+)?"
    r"(?P<logout>still logged in|crash|gone - no logout|"
    r"\w{3}\s+\w{3}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}\s+\d{4})"
)

_LAST_REBOOT_RE: Final[re.Pattern[str]] = re.compile(
    r"^reboot\s+system boot\s+\S+\s+"
    r"(?P<boot>\w{3}\s+\w{3}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}\s+\d{4})"
)

_LAST_TIME_FMT: Final[str] = "%a %b %d %H:%M:%S %Y"


def _ts_from_last_str(s: str) -> int | None:
    s = re.sub(r"\s+", " ", s.strip())
    try:
        return int(_time.mktime(_time.strptime(s, _LAST_TIME_FMT)))
    except (ValueError, OverflowError):
        return None


def parse_last(text: str) -> tuple[list[LastEntry], list[BootEntry]]:
    sessions: list[LastEntry] = []
    boots: list[BootEntry] = []
    if not text:
        return sessions, boots
    for line in text.splitlines():
        if not line.strip() or line.startswith("wtmp begins"):
            continue
        # Try reboot line first before falling through to login parsing
        rm = _LAST_REBOOT_RE.match(line)
        if rm:
            boot_ts = _ts_from_last_str(rm.group("boot"))
            if boot_ts is not None:
                boots.append(BootEntry(boot_ts=boot_ts))
            continue
        m = _LAST_LINE_RE.match(line)
        if not m:
            continue
        user = m.group("user")
        tty = m.group("tty")
        if not tty.startswith("pts"):
            continue
        login_ts = _ts_from_last_str(m.group("login"))
        if login_ts is None:
            continue
        logout_field = m.group("logout").strip()
        logout_ts: int | None
        if logout_field in {"still logged in", "crash", "gone - no logout"}:
            logout_ts = None
        else:
            logout_ts = _ts_from_last_str(logout_field)
            if logout_ts is None:
                continue
        sessions.append(
            LastEntry(
                user=user,
                tty=tty,
                from_ip=m.group("from") if m.group("from") not in {":0", "-"} else None,
                login_ts=login_ts,
                logout_ts=logout_ts,
            )
        )
    return sessions, boots


@dataclass(slots=True, frozen=True)
class PsRow:
    pid: int
    ppid: int
    stat: str
    tty: str
    user: str
    pcpu: float
    rss_kib: int
    comm: str


def parse_ps_forest(text: str) -> list[PsRow]:
    """Parse `ps -eo pid,ppid,stat,tty,user,pcpu,rss,comm --no-headers`.

    每行 8 列:pid ppid stat tty user pcpu rss comm。comm 可能含空格,放最后取剩余。
    异常行跳过,不抛。
    """
    if not text or not text.strip():
        return []
    out: list[PsRow] = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        parts = s.split(maxsplit=7)
        if len(parts) != 8:
            continue
        try:
            pid = int(parts[0])
            ppid = int(parts[1])
            pcpu = float(parts[5])
            rss = int(parts[6])
        except ValueError:
            continue
        if pcpu != pcpu:  # NaN
            continue
        out.append(
            PsRow(
                pid=pid,
                ppid=ppid,
                stat=parts[2],
                tty=parts[3],
                user=parts[4],
                pcpu=pcpu,
                rss_kib=rss,
                comm=parts[7],
            )
        )
    return out


_TMUX_LINE_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:[\w.-]+:\s+\d+\s+windows|"
    r"\s*\d+\.[\w.-]+\s+\((?:Detached|Attached)\))",
    re.MULTILINE,
)


def parse_tmux_list(text: str) -> int:
    """Count tmux + screen sessions.

    - tmux ls: `name: N windows (created ...)`
    - screen -ls: `\\tPID.tty.host\\t(Detached|Attached)`
    """
    if not text or not text.strip():
        return 0
    return len(_TMUX_LINE_RE.findall(text))


_SSHD_PID_RE: Final[re.Pattern[str]] = re.compile(r'"sshd",pid=(?P<pid>\d+),')


def _peer_ip(peer: str) -> str | None:
    peer = peer.strip()
    if not peer:
        return None
    if peer.startswith("users:"):
        return None
    if peer.startswith("["):
        end = peer.find("]")
        return peer[1:end] if end > 1 else None
    if ":" not in peer:
        return peer
    return peer.rsplit(":", 1)[0]


def parse_ssh_connections(text: str) -> dict[int, str]:
    """Parse `ss -tnp` rows into {sshd_pid: peer_ip}."""
    out: dict[int, str] = {}
    if not text or not text.strip():
        return out
    for line in text.splitlines():
        m = _SSHD_PID_RE.search(line)
        if not m:
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        users_idx = next((i for i, part in enumerate(parts) if part.startswith("users:")), None)
        peer = _peer_ip(parts[users_idx - 1]) if users_idx is not None and users_idx > 0 else None
        if peer is None:
            continue
        out[int(m.group("pid"))] = peer
    return out


def _ssh_connection_client_ip(text: str) -> str | None:
    parts = (text or "").strip().split()
    return parts[0] if len(parts) >= 4 else None


@dataclass(slots=True)
class ParsedSample:
    hostname: str | None
    load_5m: float | None
    nproc: int | None
    load_ratio: float | None
    cpu_idle_pct: float | None
    disk_root_pct: int | None
    mem_used_pct: float | None
    active_users: int
    min_idle_sec: int | None
    top_user: str | None
    top_user_from: str | None
    sessions: list[LastEntry]
    raw_excerpt: str
    errors: list[str]
    user_proc_count: int = 0
    user_proc_cpu_pct: float = 0.0
    user_proc_rss_mib: float = 0.0
    pts_foreground_busy: bool = False
    detached_workload: bool = False
    top_cmds: list[str] = field(default_factory=list)
    tmux_session_count: int = 0
    boots: list[BootEntry] = field(default_factory=list)
    notty_session_count: int = 0


_RAW_EXCERPT_LIMIT: Final[int] = 4096
_DEFAULT_USER_PROC_CPU_PCT: Final[float] = 10.0
_DEFAULT_USER_PROC_RSS_MIB: Final[float] = 1024.0


def parse_all(
    raw_text: str,
    *,
    cpu_pct_thr: float = _DEFAULT_USER_PROC_CPU_PCT,
    rss_mib_thr: float = _DEFAULT_USER_PROC_RSS_MIB,
    ignored_ssh_source_ips: set[str] | None = None,
) -> ParsedSample:
    """Top-level: split + parse all sections, return a single dataclass."""
    from backend.user_proc import summarize_user_procs

    parts = split_aggregated(raw_text)
    errors: list[str] = []
    if not parts:
        errors.append("no sections")
    hostname = parts.get("HOST", "").strip().splitlines()[0] if parts.get("HOST") else None
    load_5m, _users_uptime = parse_uptime(parts.get("UPTIME", ""))
    nproc = parse_nproc(parts.get("NPROC", ""))
    cpu_idle_pct = parse_cpu_idle_pct(parts.get("CPU", ""))
    disk = parse_df(parts.get("DF", ""))
    mem = parse_mem(parts.get("MEM", ""))

    if "WHO" not in parts and "no sections" not in errors:
        errors.append("missing WHO")
    who_summary = parse_who_w(parts.get("WHO", ""), parts.get("W", ""))

    if "LAST" not in parts and "no sections" not in errors:
        errors.append("missing LAST")
    sessions, boots = parse_last(parts.get("LAST", ""))

    if "PSF" not in parts and "no sections" not in errors:
        errors.append("missing PSF")
    ps_rows = parse_ps_forest(parts.get("PSF", ""))
    ssh_sources = parse_ssh_connections(parts.get("SSHD_CONN", ""))
    ignored_sources = set(ignored_ssh_source_ips or set())
    current_ssh_source = _ssh_connection_client_ip(parts.get("SSH_CONNECTION", ""))
    if current_ssh_source is not None:
        ignored_sources.add(current_ssh_source)
    tmux_count = parse_tmux_list(parts.get("TMUX", ""))
    user_proc = summarize_user_procs(
        ps_rows,
        tmux_session_count=tmux_count,
        cpu_pct_thr=cpu_pct_thr,
        rss_mib_thr=rss_mib_thr,
        ssh_sources=ssh_sources,
        ignored_ssh_source_ips=ignored_sources,
    )

    load_ratio: float | None = None
    if load_5m is not None and nproc and nproc > 0:
        load_ratio = round(load_5m / nproc, 4)

    excerpt = raw_text[:_RAW_EXCERPT_LIMIT] if raw_text else ""

    return ParsedSample(
        hostname=hostname,
        load_5m=load_5m,
        nproc=nproc,
        load_ratio=load_ratio,
        cpu_idle_pct=cpu_idle_pct,
        disk_root_pct=disk,
        mem_used_pct=mem,
        active_users=who_summary.active_users,
        min_idle_sec=who_summary.min_idle_sec,
        top_user=who_summary.top_user or user_proc.notty_top_user,
        top_user_from=who_summary.top_user_from or user_proc.notty_top_user_from,
        sessions=sessions,
        raw_excerpt=excerpt,
        errors=errors,
        user_proc_count=user_proc.user_proc_count,
        user_proc_cpu_pct=user_proc.user_proc_cpu_pct,
        user_proc_rss_mib=user_proc.user_proc_rss_mib,
        pts_foreground_busy=user_proc.pts_foreground_busy,
        detached_workload=user_proc.detached_workload,
        top_cmds=user_proc.top_cmds,
        tmux_session_count=user_proc.tmux_session_count,
        boots=boots,
        notty_session_count=user_proc.notty_session_count,
    )
