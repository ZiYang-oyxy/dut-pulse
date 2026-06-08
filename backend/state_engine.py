"""State engine — pure decision function from signals + config to state.

No DB / IO. Caller (collector) supplies `last_login_ts` from the sessions table.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from backend.models import State
from backend.parser import ParsedSample


@dataclass(slots=True)
class StateDecision:
    state: State
    stale: bool
    reasons: list[str] = field(default_factory=list)


def _coerce_active_users(parsed: ParsedSample, active_idle_min: int) -> int:
    """Apply the idle-min threshold from settings.

    parser only records raw idle_sec; here we collapse 'idle too long' to 'no one'.
    """
    if parsed.active_users == 0:
        return 0
    if parsed.min_idle_sec is None:
        return parsed.active_users
    if parsed.min_idle_sec > active_idle_min * 60:
        return 0
    return parsed.active_users


def _is_in_use(
    parsed: ParsedSample,
    *,
    active_idle_min: int,
) -> tuple[bool, list[str]]:
    """Spec §7 — 4 条证据,任一即在用。"""
    reasons: list[str] = []
    in_use = False

    coerced_active = _coerce_active_users(parsed, active_idle_min)
    if coerced_active > 0:
        reasons.append(
            f"{coerced_active} active pts user(s); "
            f"min_idle={parsed.min_idle_sec}s ≤ {active_idle_min}m"
        )
        in_use = True
    elif parsed.active_users > 0:
        reasons.append(
            f"{parsed.active_users} pts user(s) but min_idle={parsed.min_idle_sec}s "
            f"> {active_idle_min}m → treated as no one"
        )

    if parsed.pts_foreground_busy:
        top = parsed.top_cmds[0] if parsed.top_cmds else "non-shell"
        reasons.append(f"pts running {top}")
        in_use = True

    if parsed.detached_workload:
        reasons.append(
            f"detached workload: cpu={parsed.user_proc_cpu_pct}% "
            f"rss={parsed.user_proc_rss_mib:.0f}MiB"
        )
        in_use = True

    if parsed.tmux_session_count > 0 and parsed.user_proc_count > 0:
        reasons.append(f"{parsed.tmux_session_count} tmux/screen session(s) active")
        in_use = True

    if parsed.notty_session_count > 0:
        reasons.append(f"{parsed.notty_session_count} notty ssh session(s) active")
        in_use = True

    return in_use, reasons


def decide_state(
    parsed: ParsedSample,
    *,
    config: dict[str, Any],
    last_login_ts: int | None,
    now: int,
    reachable: bool = True,
    auth_failed: bool = False,
) -> StateDecision:
    reasons: list[str] = []

    stale_days: int = int(config.get("stale_days", 7))
    stale = False
    if last_login_ts is not None and now - last_login_ts > stale_days * 86400:
        stale = True
        reasons.append(f"no login for {(now - last_login_ts) // 86400}d ≥ {stale_days}d → STALE")

    # 鉴权失败先于 unreachable 判定:SSH 通但登录被拒,与网络失联区分。
    if auth_failed:
        reasons.append("ssh auth denied → AUTHFAIL")
        return StateDecision(state="AUTHFAIL", stale=stale, reasons=reasons)

    if not reachable:
        reasons.append("ssh unreachable → UNREACH")
        return StateDecision(state="UNREACH", stale=stale, reasons=reasons)

    if parsed.load_ratio is None and parsed.active_users == 0 and not parsed.errors:
        reasons.append("no usable signals → UNREACH")
        return StateDecision(state="UNREACH", stale=stale, reasons=reasons)

    busy_thr: float = float(config.get("load_busy_thr", 0.1))
    busy_min: float = float(config.get("load_busy_min", 4.0))
    active_idle_min: int = int(config.get("active_idle_min", 30))

    # 双段:load_5m ≥ max(busy_min, busy_thr * nproc)
    # nproc 或 load_5m 缺失退回 ratio-only(load_ratio ≥ busy_thr),
    # 仍可工作但不带绝对下限。
    has_load = False
    busy_load_thr: float | None = None
    if parsed.load_5m is not None and parsed.nproc and parsed.nproc > 0:
        busy_load_thr = max(busy_min, busy_thr * parsed.nproc)
        has_load = parsed.load_5m >= busy_load_thr
    elif parsed.load_ratio is not None:
        has_load = parsed.load_ratio >= busy_thr

    in_use, in_use_reasons = _is_in_use(parsed, active_idle_min=active_idle_min)
    reasons.extend(in_use_reasons)

    load_desc = (
        f"load_5m={parsed.load_5m} {'≥' if has_load else '<'} "
        f"max({busy_min},{busy_thr}×{parsed.nproc})={busy_load_thr}"
        if busy_load_thr is not None
        else f"load_ratio={parsed.load_ratio} thr={busy_thr}"
    )

    if in_use:
        if has_load:
            reasons.append(f"{load_desc} → BUSY")
            return StateDecision(state="BUSY", stale=stale, reasons=reasons)
        reasons.append(f"{load_desc} → OCCUPIED")
        return StateDecision(state="OCCUPIED", stale=stale, reasons=reasons)

    if has_load:
        reasons.append(f"{load_desc} → IDLE_R")
        return StateDecision(state="IDLE_R", stale=stale, reasons=reasons)
    reasons.append(f"{load_desc} → FREE")
    return StateDecision(state="FREE", stale=stale, reasons=reasons)
