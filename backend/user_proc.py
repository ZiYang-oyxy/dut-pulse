"""Process-lineage classifier.

Pure function. Given a flat ps snapshot, determine which processes are
"user-spawned" (descend from sshd / tmux / screen / dtach, or have a pts
controlling terminal) and aggregate their resource usage.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

from backend.parser import PsRow

_MUX_PREFIXES: Final[tuple[str, ...]] = ("tmux", "screen", "dtach")
_USER_ANCESTOR_PREFIXES: Final[tuple[str, ...]] = ("sshd", "tmux", "screen", "dtach")
_SHELL_NAMES: Final[frozenset[str]] = frozenset(
    {"bash", "zsh", "sh", "fish", "dash", "ksh", "tcsh", "ash"}
)
# 采样工具自己 — ps 是 AGG_CMD 的一部分,瞬时高 cpu,不应计入用户态汇总
_SAMPLER_TOOLS: Final[frozenset[str]] = frozenset({"ps"})
_MAX_DEPTH: Final[int] = 64


@dataclass(slots=True)
class UserProcSummary:
    user_proc_count: int = 0
    user_proc_cpu_pct: float = 0.0
    user_proc_rss_mib: float = 0.0
    pts_foreground_busy: bool = False
    detached_workload: bool = False
    top_cmds: list[str] = field(default_factory=list)
    tmux_session_count: int = 0


def _comm_matches_prefix(comm: str, prefixes: tuple[str, ...]) -> bool:
    c = comm.strip()
    return any(c.startswith(p) for p in prefixes)


def _build_children_index(rows: list[PsRow]) -> dict[int, list[int]]:
    idx: dict[int, list[int]] = {}
    for r in rows:
        if r.ppid == r.pid:  # 自指,跳过
            continue
        idx.setdefault(r.ppid, []).append(r.pid)
    return idx


def _subtree_has_pts(
    root_pid: int,
    by_pid: dict[int, PsRow],
    children: dict[int, list[int]],
) -> bool:
    """BFS root_pid 子树,任一节点 tty=pts/* 即返回 True。深度上限防爆。"""
    stack: list[tuple[int, int]] = [(root_pid, 0)]
    visited: set[int] = set()
    while stack:
        pid, depth = stack.pop()
        if pid in visited or depth >= _MAX_DEPTH:
            continue
        visited.add(pid)
        row = by_pid.get(pid)
        if row is not None and row.tty.startswith("pts"):
            return True
        for child in children.get(pid, ()):
            if child not in visited:
                stack.append((child, depth + 1))
    return False


def _is_user_proc(
    pid: int,
    by_pid: dict[int, PsRow],
    children: dict[int, list[int]],
) -> bool:
    """True iff pid 在『真用户活动子树』中。

    遍历 pid → 自身 → 祖先,找**最近的**满足 comm 命中 sshd/tmux/screen/dtach
    的节点作为『锚点』。若锚点是 mux(tmux/screen/dtach),直接判 True。
    若锚点是 sshd,要求该锚点的子树**包含至少一个 pts** 控制终端 — 这是
    『真用户登录』的标志(中心机的 `ssh user@host 'cmd'` 不分配 pts,子树全 tty='?')。

    遍历过程中遇到 pts 节点也直接判 True(用户已经在 pts 上,毋须查锚点)。
    """
    row = by_pid.get(pid)
    if row is None:
        return False

    visited: set[int] = set()
    cur: int | None = pid
    depth = 0
    while cur is not None and cur not in visited and depth < _MAX_DEPTH:
        visited.add(cur)
        node = by_pid.get(cur)
        if node is None:
            return False
        if node.tty.startswith("pts"):
            return True
        if _comm_matches_prefix(node.comm, _MUX_PREFIXES):
            return True  # mux 一定带真 pts session
        if _comm_matches_prefix(node.comm, _USER_ANCESTOR_PREFIXES):
            # 此处 comm 必为 sshd(mux 已上面拦下)。
            # 跳过 daemon-level sshd(由 init/systemd 拉起,ppid==1):
            # daemon 子树会同时含中心机探测分支和真用户分支,在此处判会过度
            # 包含 daemon 自身这个 supervisor 进程。继续向上找连接级 sshd。
            if node.ppid == 1:
                cur = node.ppid if node.ppid != cur else None
                depth += 1
                continue
            # 连接级 sshd:子树有 pts 才算真用户,否则是中心机探测之类的。
            return _subtree_has_pts(cur, by_pid, children)
        cur = node.ppid if node.ppid != cur else None  # 防自指
        depth += 1
    return False


def summarize_user_procs(
    rows: list[PsRow],
    *,
    tmux_session_count: int,
    cpu_pct_thr: float,
    rss_mib_thr: float,
) -> UserProcSummary:
    if not rows:
        return UserProcSummary(tmux_session_count=tmux_session_count)

    by_pid = {r.pid: r for r in rows}
    children = _build_children_index(rows)

    user_rows: list[PsRow] = [
        r for r in rows if r.comm not in _SAMPLER_TOOLS and _is_user_proc(r.pid, by_pid, children)
    ]
    if not user_rows:
        return UserProcSummary(tmux_session_count=tmux_session_count)

    cpu_sum = sum(r.pcpu for r in user_rows)
    rss_sum_mib = sum(r.rss_kib for r in user_rows) / 1024.0

    pts_fg = any(
        r.tty.startswith("pts") and "+" in r.stat and r.comm not in _SHELL_NAMES for r in user_rows
    )

    detached_rows = [r for r in user_rows if r.tty == "?"]
    det_cpu = sum(r.pcpu for r in detached_rows)
    det_rss_mib = sum(r.rss_kib for r in detached_rows) / 1024.0
    detached = (det_cpu > cpu_pct_thr) or (det_rss_mib > rss_mib_thr)

    seen: set[str] = set()
    top: list[str] = []
    for r in sorted(user_rows, key=lambda r: -r.pcpu):
        if r.comm in seen:
            continue
        seen.add(r.comm)
        top.append(r.comm)
        if len(top) == 3:
            break

    return UserProcSummary(
        user_proc_count=len(user_rows),
        user_proc_cpu_pct=round(cpu_sum, 2),
        user_proc_rss_mib=round(rss_sum_mib, 2),
        pts_foreground_busy=pts_fg,
        detached_workload=detached,
        top_cmds=top,
        tmux_session_count=tmux_session_count,
    )
