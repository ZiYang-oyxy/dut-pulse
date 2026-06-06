"""DUT Pulse — operational CLI.

Usage:
  python -m backend.cli init-db   [--db PATH]
  python -m backend.cli show-config [--db PATH]
  python -m backend.cli set-config KEY=VALUE [...] [--db PATH]
  python -m backend.cli add-host SSH_TARGET [--hostname N] [--category C]
                                 [--group G] [--tag X] [--db PATH]
  python -m backend.cli edit-host LOCATOR [--category C] [--group G]
                                  [--set-tags a,b,c] [--add-tag X]
                                  [--remove-tag Y] [--db PATH]
  python -m backend.cli list-hosts [--db PATH]
  python -m backend.cli dashboard [--db PATH] [--category C] [--group G] [--tag X]
                                  [--state S] [-q TEXT] [--sort KEY]
                                  [--window W] [--no-color] [--no-heat] [--json]
  python -m backend.cli prune    [--db PATH] [--now TS]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from typing import Any

from backend.db import (
    add_host,
    get_all_settings,
    get_host,
    get_host_by_target,
    init_db,
    list_hosts,
    prune_old_data,
    update_settings,
)
from backend.models import HostIn

# Sentinel to distinguish "flag not passed" from "flag passed with empty string"
# (used by edit-host to differentiate `--category foo`, `--category ""`, and absence).
_UNSET: Any = object()


def _db_path(args: argparse.Namespace) -> str:
    return args.db or os.environ.get("DUT_PULSE_DB", "/var/lib/dut-pulse/db.sqlite")


def _coerce(v: str) -> Any:
    """Best-effort JSON parse of a CLI value."""
    if v.lower() == "null":
        return None
    try:
        return json.loads(v)
    except json.JSONDecodeError:
        return v


def cmd_init_db(args: argparse.Namespace) -> int:
    init_db(_db_path(args)).close()
    print(json.dumps({"db": _db_path(args), "ok": True}))
    return 0


def cmd_show_config(args: argparse.Namespace) -> int:
    conn = init_db(_db_path(args))
    print(json.dumps(get_all_settings(conn), indent=2, ensure_ascii=False))
    return 0


def cmd_set_config(args: argparse.Namespace) -> int:
    conn = init_db(_db_path(args))
    patch: dict[str, Any] = {}
    for kv in args.kv:
        if "=" not in kv:
            print(f"bad arg: {kv}", file=sys.stderr)
            return 2
        k, v = kv.split("=", 1)
        patch[k] = _coerce(v)
    out = update_settings(conn, patch)
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def cmd_add_host(args: argparse.Namespace) -> int:
    conn = init_db(_db_path(args))
    h = add_host(
        conn,
        HostIn(
            hostname=args.hostname or args.ssh_target,
            ssh_target=args.ssh_target,
            jump_target=args.jump,
            category=args.category,
            group_name=args.group,
            tags=args.tag or [],
        ),
    )
    print(json.dumps(h.model_dump(), indent=2, ensure_ascii=False))
    return 0


def cmd_edit_host(args: argparse.Namespace) -> int:
    from backend.db import update_host
    from backend.models import HostPatch

    # Manual mutex: argparse mutually_exclusive_group + action="append" plays poorly.
    if args.set_tags is not None and (args.add_tag or args.remove_tag):
        print(
            "error: --set-tags is mutually exclusive with --add-tag/--remove-tag",
            file=sys.stderr,
        )
        return 2

    has_category = args.category is not _UNSET
    has_group = args.group is not _UNSET
    has_set_tags = args.set_tags is not None
    has_tag_mut = bool(args.add_tag or args.remove_tag)
    if not (has_category or has_group or has_set_tags or has_tag_mut):
        print(
            "error: at least one of --category/--group/--set-tags/--add-tag/--remove-tag required",
            file=sys.stderr,
        )
        return 2

    conn = init_db(_db_path(args))
    if args.locator.isdigit():
        host = get_host(conn, int(args.locator))
    else:
        host = get_host_by_target(conn, args.locator)
    if host is None:
        print(
            json.dumps({"error": "host not found", "locator": args.locator}),
            file=sys.stderr,
        )
        return 2

    patch_fields: dict[str, Any] = {}
    if has_category:
        patch_fields["category"] = args.category or None
    if has_group:
        patch_fields["group_name"] = args.group or None
    if has_set_tags:
        patch_fields["tags"] = (
            [] if args.set_tags == "" else [t for t in args.set_tags.split(",") if t]
        )
    elif has_tag_mut:
        new_tags = list(host.tags)
        for t in args.add_tag:
            if t not in new_tags:
                new_tags.append(t)
        for t in args.remove_tag:
            if t in new_tags:
                new_tags.remove(t)
        patch_fields["tags"] = new_tags

    after = update_host(conn, host.id, HostPatch(**patch_fields))
    if after is None:
        print(json.dumps({"error": "update failed"}), file=sys.stderr)
        return 1
    print(json.dumps(after.model_dump(), indent=2, ensure_ascii=False))
    return 0


def cmd_list_hosts(args: argparse.Namespace) -> int:
    conn = init_db(_db_path(args))
    hosts = [h.model_dump() for h in list_hosts(conn)]
    print(json.dumps(hosts, indent=2, ensure_ascii=False))
    return 0


# ------------------------------------------------------------------ ls --

# 状态 → (中文名, ANSI 前景色)。与 frontend/src/lib/states.ts STATE_INFO 对齐。
# 颜色:BUSY 红 / OCCUPIED 橙(亮黄回退) / IDLE_R 蓝 / FREE 绿 / UNREACH 灰。
_STATE_LABEL: dict[str, str] = {
    "BUSY": "占用",
    "OCCUPIED": "在用",
    "IDLE_R": "空跑",
    "FREE": "空闲",
    "UNREACH": "失联",
}


# 24-bit truecolor,与 frontend/src/index.css 的 --state-* 一致:
#   busy=#FF5577  occupied=#FFB347  idle=#58D6FF  free=#00E0A4
#   unreach=#51616A  stale=#6F8087
# 终端不支持 truecolor 时(罕见)会被忽略并回退到默认色;不影响表格结构。
def _fg(r: int, g: int, b: int) -> str:
    return f"\x1b[38;2;{r};{g};{b}m"


_STATE_ANSI: dict[str, str] = {
    "BUSY": _fg(0xFF, 0x55, 0x77),
    "OCCUPIED": _fg(0xFF, 0xB3, 0x47),
    "IDLE_R": _fg(0x58, 0xD6, 0xFF),
    "FREE": _fg(0x00, 0xE0, 0xA4),
    "UNREACH": _fg(0x51, 0x61, 0x6A),
}
_STALE_ANSI = _fg(0x6F, 0x80, 0x87)
_ANSI_RESET = "\x1b[0m"
_ANSI_DIM = "\x1b[2m"
_ANSI_BOLD = "\x1b[1m"
_ANSI_ITALIC = "\x1b[3m"

# CPU / 内存 / 磁盘阈值(对齐 frontend/src/lib/thresholds.ts)
_THR = {
    "cpu": (70, 90),
    "mem": (80, 92),
    "disk": (80, 90),
}


def _level_ansi(pct: float | None, kind: str) -> tuple[str, bool]:
    """阈值染色 → (ansi_prefix, bold)。warn=橙,danger=红+加粗,ok=无色。"""
    if pct is None:
        return ("", False)
    warn, danger = _THR[kind]
    if pct >= danger:
        return (_STATE_ANSI["BUSY"], True)
    if pct >= warn:
        return (_STATE_ANSI["OCCUPIED"], False)
    return ("", False)


def _hsl_to_rgb(h: float, s: float, light: float) -> tuple[int, int, int]:
    """hsl(h°, s%, l%) → (r, g, b),与 CSS hsl() 同算法。"""
    h6 = (h % 360) / 60.0
    chroma = (1 - abs(2 * light - 1)) * s
    x = chroma * (1 - abs(h6 % 2 - 1))
    if h6 < 1:
        r1, g1, b1 = chroma, x, 0.0
    elif h6 < 2:
        r1, g1, b1 = x, chroma, 0.0
    elif h6 < 3:
        r1, g1, b1 = 0.0, chroma, x
    elif h6 < 4:
        r1, g1, b1 = 0.0, x, chroma
    elif h6 < 5:
        r1, g1, b1 = x, 0.0, chroma
    else:
        r1, g1, b1 = chroma, 0.0, x
    m = light - chroma / 2
    return (
        max(0, min(255, round((r1 + m) * 255))),
        max(0, min(255, round((g1 + m) * 255))),
        max(0, min(255, round((b1 + m) * 255))),
    )


# 热力条字符块 —— 用 U+2588 FULL BLOCK 加前景色,1 桶 = 1 字符宽。
# 背景色方案被弃:很多终端的"亮度"会被主题反转,前景色更稳定。
_BLOCK = "█"
_BLOCK_EMPTY = "·"  # NONE / 无登录:暗淡占位


def _state_block_rgb(s: str) -> tuple[int, int, int] | None:
    """状态 → (r,g,b);NONE 返回 None(用低亮占位字符)。"""
    rgb_map = {
        "BUSY": (0xFF, 0x55, 0x77),
        "OCCUPIED": (0xFF, 0xB3, 0x47),
        "IDLE_R": (0x58, 0xD6, 0xFF),
        "FREE": (0x00, 0xE0, 0xA4),
        "UNREACH": (0x51, 0x61, 0x6A),
    }
    return rgb_map.get(s)


def _render_state_heatbar(buckets: list[str]) -> str:
    """对应前端 Heatbar:左→右 = 老→新,1 桶 = 1 字符。NONE 显示低亮 ·。"""
    out: list[str] = []
    for b in buckets:
        rgb = _state_block_rgb(b)
        if rgb is None:
            out.append(f"{_ANSI_DIM}{_BLOCK_EMPTY}{_ANSI_RESET}")
        else:
            out.append(f"{_fg(*rgb)}{_BLOCK}{_ANSI_RESET}")
    return "".join(out)


def _render_login_freqbar(counts: list[int]) -> str:
    """对应前端 FreqBar + loginHeatColor:每桶按计数归一化亮度。

    前端用 rgba(255,85,119, 0.15+0.85*(count/max)) 叠在透明底色上;终端没法 alpha,
    用 RGB 在 (0,0,0) → (255,85,119) 之间线性插值,效果上一致(深→浅按计数变化)。
    count=0 显示低亮 ·,与 NONE 占位一致。
    """
    if not counts:
        return ""
    mx = max(counts)
    out: list[str] = []
    for c in counts:
        if c <= 0:
            out.append(f"{_ANSI_DIM}{_BLOCK_EMPTY}{_ANSI_RESET}")
            continue
        # 与前端 loginHeatColor 同曲线
        alpha = 0.15 + 0.85 * (c / max(1, mx))
        r = round(255 * alpha)
        g = round(85 * alpha)
        b = round(119 * alpha)
        out.append(f"{_fg(r, g, b)}{_BLOCK}{_ANSI_RESET}")
    return "".join(out)


def _vacancy_ansi(rate: float | None) -> str:
    """空置率连续色,对齐 frontend states.ts vacancyColor:hsl(rate*130, 70%, 48%)。"""
    if rate is None:
        return ""
    r = max(0.0, min(1.0, rate))
    rgb = _hsl_to_rgb(r * 130, 0.70, 0.48)
    return _fg(*rgb)


def _fmt_duration(sec: int | None) -> str:
    """与 frontend/src/lib/format.ts formatDuration 对齐。"""
    if sec is None:
        return "—"
    s = max(0, int(sec))
    if s < 60:
        return f"{s}s"
    m = s // 60
    if m < 60:
        return f"{m}m"
    h = m // 60
    if h < 24:
        rm = m % 60
        return f"{h}h {rm}m" if rm else f"{h}h"
    d = h // 24
    rh = h % 24
    return f"{d}d {rh}h" if rh else f"{d}d"


def _fmt_pct(p: float | None) -> str:
    if p is None:
        return "—"
    return f"{round(p)}%"


def _fmt_vacancy(rate: float | None) -> str:
    if rate is None:
        return "—"
    return f"{round(rate * 100)}%"


def _fmt_user_cell(c: dict[str, Any]) -> str:
    """`user@ip ×N` —— 与 HostRow.tsx userCell 对齐。"""
    top_user = c.get("top_user")
    if not top_user:
        return "—"
    src = c.get("top_user_from")
    out = f"{top_user}@{src}" if src else top_user
    n = c.get("active_users")
    if n is not None and n >= 2:
        out += f" ×{n}"
    return out


def _ip_of(ssh_target: str) -> str:
    return ssh_target.split("@", 1)[1] if "@" in ssh_target else ssh_target


# 与 frontend HostRow.TagsCell TAG_DISPLAY_LIMIT 对齐
_TAG_DISPLAY_LIMIT = 3


def _fmt_tags(tags: list[str] | None) -> str:
    """`#a #b #c +N` —— 与 HostRow TagsCell 折叠规则对齐;空数组显示 '—'。"""
    if not tags:
        return "—"
    head = tags[:_TAG_DISPLAY_LIMIT]
    rendered = " ".join(f"#{t}" for t in head)
    overflow = len(tags) - len(head)
    if overflow > 0:
        rendered += f" +{overflow}"
    return rendered


# 与 PRIORITY = ["BUSY","IDLE_R","OCCUPIED","FREE","UNREACH"] 一致
_STATE_PRIORITY: dict[str, int] = {
    "BUSY": 0,
    "IDLE_R": 1,
    "OCCUPIED": 2,
    "FREE": 3,
    "UNREACH": 4,
}


def _sort_key(item: dict[str, Any], key: str) -> tuple[int, Any]:
    """(missing_flag, value):缺失值恒沉底,与前端 compareNumber 一致。"""
    cur = item["current"]
    if key == "hostname":
        return (0, item["hostname"])
    if key == "state":
        return (0, _STATE_PRIORITY.get(item["state"], 99))
    if key == "min_idle_sec":
        v = cur.get("min_idle_sec")
    elif key == "vacancy_rate":
        v = item.get("vacancy_rate")
    else:
        return (0, 0)
    return (1, 0) if v is None else (0, v)


_SORT_KEYS = (
    "hostname",
    "state",
    "min_idle_sec",
    "vacancy_rate",
)


def _visible_len(s: str) -> int:
    """ANSI 转义不占宽度;CJK 字符按 2 列计宽。"""
    import re
    import unicodedata

    plain = re.sub(r"\x1b\[[0-9;]*m", "", s)
    w = 0
    for ch in plain:
        w += 2 if unicodedata.east_asian_width(ch) in ("F", "W") else 1
    return w


def _pad(s: str, width: int, *, right: bool = False) -> str:
    deficit = width - _visible_len(s)
    if deficit <= 0:
        return s
    return (" " * deficit) + s if right else s + (" " * deficit)


def _render_table(items: list[dict[str, Any]], *, color: bool, heat: bool = True) -> str:
    """渲染人类可读表格。列与首页一致 —— 含右侧「活跃/登录」热力条(color + heat 时)。

    最右列在每行渲染两行:第 1 行 = state heatbar(左老→右新),第 2 行 = login freqbar。
    无色模式或显式 heat=False 时省略热力条(纯字符块在无色下没意义)。
    """
    show_heat = color and heat and any(it.get("heatmap") for it in items)
    headers = [
        "主机",
        "IP",
        "状态",
        "离开时长",
        "活跃来源",
        "类型",
        "分组",
        "标签",
        "CPU",
        "内存",
        "磁盘",
        "空置率",
    ]
    right_align = {3, 8, 9, 10, 11}  # 离开时长、CPU、内存、磁盘、空置率
    if show_heat:
        headers.append("活跃 / 登录")

    rows: list[list[str]] = []
    for it in items:
        cur = it["current"]
        state = it["state"]
        stale = bool(it.get("stale")) and state != "UNREACH"
        faded = state == "UNREACH" or stale  # 对应前端的 opacity-40

        label = _STATE_LABEL.get(state, state)
        host = it["hostname"]
        ip = _ip_of(it["ssh_target"])
        idle = _fmt_duration(cur.get("min_idle_sec"))
        user = _fmt_user_cell(cur)
        cpu_pct = cur.get("cpu_busy_pct")
        mem_pct = cur.get("mem_used_pct")
        disk_pct = cur.get("disk_root_pct")
        vac_rate = it.get("vacancy_rate")
        cpu = _fmt_pct(cpu_pct)
        mem = _fmt_pct(mem_pct)
        disk = _fmt_pct(disk_pct)
        vac = _fmt_vacancy(vac_rate)
        # 类型 / 分组 / 标签:始终纯文本(ANSI chip 在终端表格里没意义)
        category_cell = it.get("category") or "—"
        group_cell = it.get("group") or "—"
        tags_cell = _fmt_tags(it.get("tags") or [])

        if color:
            state_ansi = _STATE_ANSI.get(state, "")
            # 状态格:主状态色加粗;沉寂时追加灰色斜体「·沉寂」(对应前端虚线 stale 边)
            if stale:
                state_cell = (
                    f"{state_ansi}{_ANSI_BOLD}{label}{_ANSI_RESET}"
                    f"{_STALE_ANSI}{_ANSI_ITALIC}·沉寂{_ANSI_RESET}"
                )
            else:
                state_cell = f"{state_ansi}{_ANSI_BOLD}{label}{_ANSI_RESET}"

            if faded:
                # 失联/沉寂行整体 dim,呼应前端 opacity-40。dim 优先于阈值/渐变染色,
                # 与前端"行级 fade 包住所有数值列"的视觉一致。
                host_cell = f"{_ANSI_DIM}{host}{_ANSI_RESET}"
                ip = f"{_ANSI_DIM}{ip}{_ANSI_RESET}"
                idle = f"{_ANSI_DIM}{idle}{_ANSI_RESET}"
                user = f"{_ANSI_DIM}{user}{_ANSI_RESET}"
                cpu = f"{_ANSI_DIM}{cpu}{_ANSI_RESET}"
                mem = f"{_ANSI_DIM}{mem}{_ANSI_RESET}"
                disk = f"{_ANSI_DIM}{disk}{_ANSI_RESET}"
                vac = f"{_ANSI_DIM}{vac}{_ANSI_RESET}"
            else:
                host_cell = host
                # CPU / MEM / DISK:warn=橙,danger=红+加粗(对齐 thresholds.ts)
                for label_cell, raw, kind, formatted in (
                    ("cpu", cpu_pct, "cpu", cpu),
                    ("mem", mem_pct, "mem", mem),
                    ("disk", disk_pct, "disk", disk),
                ):
                    ansi, bold = _level_ansi(raw, kind)
                    if ansi:
                        styled = f"{ansi}{_ANSI_BOLD if bold else ''}{formatted}{_ANSI_RESET}"
                        if label_cell == "cpu":
                            cpu = styled
                        elif label_cell == "mem":
                            mem = styled
                        else:
                            disk = styled
                # 空置率:0→红 / 0.5→黄 / 1.0→绿 连续渐变(对齐 vacancyColor)
                vac_ansi = _vacancy_ansi(vac_rate)
                if vac_ansi:
                    vac = f"{vac_ansi}{_ANSI_BOLD}{vac}{_ANSI_RESET}"
        else:
            host_cell = host
            state_cell = label + ("·沉寂" if stale else "")

        cells = [
            host_cell,
            ip,
            state_cell,
            idle,
            user,
            category_cell,
            group_cell,
            tags_cell,
            cpu,
            mem,
            disk,
            vac,
        ]
        if show_heat:
            heat_state = _render_state_heatbar(it.get("heatmap") or [])
            heat_login = _render_login_freqbar(it.get("login_heatmap") or [])
            # faded 时整体 dim,与其他列一致
            if faded and heat_state:
                heat_state = f"{_ANSI_DIM}{heat_state}{_ANSI_RESET}"
                heat_login = f"{_ANSI_DIM}{heat_login}{_ANSI_RESET}"
            cells.append(f"{heat_state}\n{heat_login}" if heat_state else "")
        rows.append(cells)

    # 把每个单元格预先 split 成 sub-rows(支持热力条单格双行)
    split_rows: list[list[list[str]]] = [[c.split("\n") for c in r] for r in rows]

    widths = [_visible_len(h) for h in headers]
    for sr in split_rows:
        for i, lines in enumerate(sr):
            for line in lines:
                widths[i] = max(widths[i], _visible_len(line))

    def fmt_visual_row(sr: list[list[str]]) -> list[str]:
        height = max((len(lines) for lines in sr), default=1)
        out_lines: list[str] = []
        for li in range(height):
            cells = []
            for i, lines in enumerate(sr):
                cell = lines[li] if li < len(lines) else ""
                cells.append(_pad(cell, widths[i], right=(i in right_align)))
            out_lines.append("  ".join(cells).rstrip())
        return out_lines

    out: list[str] = []
    out.append("  ".join(_pad(h, widths[i]) for i, h in enumerate(headers)))
    out.append("  ".join("-" * widths[i] for i in range(len(headers))))
    if not split_rows:
        out.append("(no hosts)")
    else:
        for sr in split_rows:
            out.extend(fmt_visual_row(sr))
    return "\n".join(out)


def cmd_dashboard(args: argparse.Namespace) -> int:
    """像首页那样列出主机(去掉「活跃/登录」热力条)。

    复用 backend.api.hosts.list_hosts_endpoint —— 它是普通函数,Depends 默认值
    仅在 FastAPI 路由调用时被解析,这里直接按位置传 conn/cfg 即可。
    """
    from backend.api.hosts import list_hosts_endpoint
    from backend.db import get_all_settings

    conn = init_db(_db_path(args))
    cfg = get_all_settings(conn)
    resp = list_hosts_endpoint(
        conn=conn,
        cfg=cfg,
        category=[args.category] if args.category else [],
        group=[args.group] if args.group else [],
        tag=[args.tag] if args.tag else [],
        state=args.state,
        q=args.q,
        window=args.window,
        limit=1000,
        offset=0,
    )
    items = [h.model_dump() for h in resp.hosts]

    if args.sort:
        items.sort(key=lambda it: _sort_key(it, args.sort))
    else:
        # 默认:正常机在前,失联/沉寂沉底,组内按 state 优先级。
        items.sort(
            key=lambda it: (
                1 if (it["state"] == "UNREACH" or it.get("stale")) else 0,
                _STATE_PRIORITY.get(it["state"], 99),
                it["hostname"],
            )
        )

    if args.json:
        # 去掉前端专属字段(heatmap / login_heatmap / vacancy buckets 之外的)
        # 让输出聚焦表格列;保留 vacancy_rate 与 current 全字段以便脚本拼装。
        for it in items:
            it.pop("heatmap", None)
            it.pop("login_heatmap", None)
        print(json.dumps({"hosts": items}, indent=2, ensure_ascii=False))
        return 0

    color = (not args.no_color) and sys.stdout.isatty()
    print(_render_table(items, color=color, heat=not args.no_heat))
    return 0


def cmd_prune(args: argparse.Namespace) -> int:
    conn = init_db(_db_path(args))
    cfg = get_all_settings(conn)
    now = int(args.now) if args.now is not None else int(time.time())
    res = prune_old_data(
        conn,
        retention_days=cfg["retention_days"],
        raw_excerpt_keep_hours=cfg["raw_excerpt_keep_hours"],
        now=now,
    )
    print(
        json.dumps(
            {
                "deleted_samples": res.deleted_samples,
                "stripped_raw": res.stripped_raw,
                "deleted_state_changes": res.deleted_state_changes,
                "deleted_sessions": res.deleted_sessions,
            },
            indent=2,
        )
    )
    return 0


def _make_executor():
    from backend.ssh_runner import AsyncSshExecutor

    return AsyncSshExecutor()


def cmd_sample_now(args: argparse.Namespace) -> int:
    from backend.collector import sample_one

    conn = init_db(_db_path(args))
    if args.host.isdigit():
        host = get_host(conn, int(args.host))
    else:
        host = get_host_by_target(conn, args.host)
    if host is None:
        print(json.dumps({"error": "host not found", "input": args.host}), file=sys.stderr)
        return 2

    executor = _make_executor()
    cfg = get_all_settings(conn)

    res = asyncio.run(sample_one(host, executor, conn, cfg))
    print(
        json.dumps(
            {
                "host_id": res.host_id,
                "state": res.state,
                "stale": res.stale,
                "sample_id": res.sample_id,
                "error": res.error,
                "reasons": res.reasons,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--db",
        help="path to SQLite db (default $DUT_PULSE_DB or /var/lib/dut-pulse/db.sqlite)",
    )

    p = argparse.ArgumentParser(prog="dut-pulse-cli", parents=[common])
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init-db", parents=[common]).set_defaults(func=cmd_init_db)
    sub.add_parser("show-config", parents=[common]).set_defaults(func=cmd_show_config)

    sp = sub.add_parser("set-config", parents=[common])
    sp.add_argument("kv", nargs="+", help="KEY=VALUE pairs (VALUE is JSON)")
    sp.set_defaults(func=cmd_set_config)

    sp = sub.add_parser("add-host", parents=[common])
    sp.add_argument("ssh_target")
    sp.add_argument("--hostname")
    sp.add_argument("--category")
    sp.add_argument("--group")
    sp.add_argument("--tag", action="append")
    sp.add_argument("--jump", help="optional jump host, e.g. jump@192.0.2.1")
    sp.set_defaults(func=cmd_add_host)

    sp = sub.add_parser("edit-host", parents=[common], help="edit a host's category/group/tags")
    sp.add_argument("locator", help="host id (number) or ssh_target")
    sp.add_argument("--category", default=_UNSET, help="set category; '' to clear")
    sp.add_argument("--group", default=_UNSET, help="set group; '' to clear")
    sp.add_argument(
        "--set-tags",
        default=None,
        help="comma-separated tag list (replaces); '' clears all tags",
    )
    sp.add_argument("--add-tag", action="append", default=[])
    sp.add_argument("--remove-tag", action="append", default=[])
    sp.set_defaults(func=cmd_edit_host)

    sub.add_parser("list-hosts", parents=[common]).set_defaults(func=cmd_list_hosts)

    sp = sub.add_parser(
        "dashboard",
        parents=[common],
        help="print host dashboard (mirrors web home, minus heatmap column)",
    )
    sp.add_argument("--category")
    sp.add_argument("--group")
    sp.add_argument("--tag")
    sp.add_argument("--state", help="filter to one state: BUSY/OCCUPIED/IDLE_R/FREE/UNREACH")
    sp.add_argument("-q", dest="q", help="match hostname or ssh_target substring")
    sp.add_argument(
        "--sort",
        choices=_SORT_KEYS,
        help="sort key (default: abnormal-last + state priority + hostname)",
    )
    sp.add_argument(
        "--window",
        default="24h",
        help="vacancy-rate window (1h/6h/24h/7d/30d, default 24h)",
    )
    sp.add_argument("--no-color", action="store_true", help="disable ANSI colors")
    sp.add_argument(
        "--no-heat",
        action="store_true",
        help="hide right-most state/login heatbars (auto-hidden when not a TTY)",
    )
    sp.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    sp.set_defaults(func=cmd_dashboard)

    sp = sub.add_parser("prune", parents=[common])
    sp.add_argument("--now", help="epoch seconds (override for tests)")
    sp.set_defaults(func=cmd_prune)

    sp = sub.add_parser(
        "sample-now", parents=[common], help="trigger one sample for a host (live SSH)"
    )
    sp.add_argument("host", help="ssh_target like root@1.2.3.4 or numeric host id")
    sp.set_defaults(func=cmd_sample_now)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
