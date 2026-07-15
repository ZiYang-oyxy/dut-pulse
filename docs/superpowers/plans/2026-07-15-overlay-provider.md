# Overlay Provider 插件机制 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers-extended-cc:subagent-driven-development (recommended) or superpowers-extended-cc:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为 dut-pulse 加一个通用、可选、无业务语义的 overlay provider 插件机制，让仓外插件为每台 host 附加叠加信息，前端在 `StateBadge` 上显示标记点、在详情页显示条目区块。

**Architecture:** 后端 `backend/overlay.py` 定义 `OverlayProvider` 协议 + `importlib` 加载器 + `normalize_overlay` fail-open 规范化边界；`backend/app.py` 在 lifespan 加载 provider，在 `/api/hosts`、`/api/hosts/{id}` 拌入可选 `overlay` 字段（fail-open + wait_for 超时）。前端 `types.ts` 加可选 `HostOverlay` 类型，`StateBadge` 加标记点，详情页加通用 `OverlayEntries` 组件。未配置插件时行为与现状零差异。

**Tech Stack:** Python 3.11 / FastAPI / asyncpg（后端）；React 18 / TypeScript / Vitest + Testing Library（前端）。

**User decisions (already made):**
- "这些都是业务逻辑，有什么办法不落到这个仓吗？或者搞个外部目录" → 只加通用插件挂载点，业务逻辑全在仓外。
- "首页上，有预约的在状态条中间加一个小圆点，鼠标移上去能显示预约人" → 首页 `StateBadge` 标记点 + tooltip。
- "主机页上，添加一个预约行" → 详情页条目区块。
- 圆点含义 = "当前正在进行中的预约"（由仓外 provider 定义 marker 语义，本仓不关心）。
- overlay 详情接口层级 = 顶层 `response.overlay`（非 `response.host.overlay`），前端读 `q.data.overlay`。
- 两轮 codex review 加固点：importlib 加载不污染 sys.path、fail-open 规范化边界、超时语义为软超时+可信插件已接受风险、entries 排序归后端。

**Spec:** `docs/superpowers/specs/2026-07-15-overlay-provider-design.md`

---

### Task 0: overlay 契约 + importlib 加载器

**Goal:** 新建 `backend/overlay.py`，定义无业务语义的 overlay dataclass/Protocol 与不污染 sys.path 的 provider 加载器。

**Files:**
- Create: `backend/overlay.py`
- Test: `tests/test_overlay_loader.py`

**Acceptance Criteria:**
- [ ] `HostRef` / `OverlayEntry` / `HostOverlay` dataclass 与 `OverlayProvider` Protocol 定义完整。
- [ ] 未设 `DUT_PULSE_PLUGINS_DIR` → `load_overlay_provider()` 返回 `None`，无 warning。
- [ ] 设了目录但入口文件缺失/import 抛错/无 `get_provider` → 返回 `None` + `log.warning`。
- [ ] 正常 fake provider 文件 → 返回该 provider。
- [ ] 同进程内换目录再加载 → 拿到新 provider（不被 `sys.modules` 缓存污染）。

**Verify:** `.venv/bin/pytest tests/test_overlay_loader.py -v` → all PASS

**Steps:**

- [ ] **Step 1: 写失败测试** `tests/test_overlay_loader.py`

```python
import textwrap
from pathlib import Path

from backend.overlay import HostOverlay, HostRef, OverlayEntry, load_overlay_provider


def _write_provider(dir_path: Path, marker_val: bool) -> None:
    (dir_path / "dut_pulse_overlay.py").write_text(
        textwrap.dedent(
            f"""
            from backend.overlay import HostOverlay

            class _P:
                async def fetch_markers(self, hosts, now_ts):
                    return {{h.id: HostOverlay(marker={marker_val}, marker_label="x",
                             marker_tooltip=None, entries=[]) for h in hosts}}
                async def fetch_host(self, host, now_ts):
                    return HostOverlay(marker={marker_val}, marker_label="x",
                             marker_tooltip=None, entries=[])

            def get_provider():
                return _P()
            """
        )
    )


def test_no_env_returns_none(monkeypatch):
    monkeypatch.delenv("DUT_PULSE_PLUGINS_DIR", raising=False)
    assert load_overlay_provider() is None


def test_bad_dir_returns_none_with_warning(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("DUT_PULSE_PLUGINS_DIR", str(tmp_path))  # 空目录,无入口文件
    with caplog.at_level("WARNING"):
        assert load_overlay_provider() is None
    assert any("overlay provider" in r.message for r in caplog.records)


def test_valid_provider_loaded(monkeypatch, tmp_path):
    _write_provider(tmp_path, True)
    monkeypatch.setenv("DUT_PULSE_PLUGINS_DIR", str(tmp_path))
    p = load_overlay_provider()
    assert p is not None
    assert hasattr(p, "fetch_markers") and hasattr(p, "fetch_host")


def test_reload_not_cached(monkeypatch, tmp_path):
    # 两个不同目录各有自己的 provider,换目录再加载须拿到新的(不被 sys.modules 缓存)
    d1 = tmp_path / "a"; d1.mkdir(); _write_provider(d1, True)
    d2 = tmp_path / "b"; d2.mkdir(); _write_provider(d2, False)
    monkeypatch.setenv("DUT_PULSE_PLUGINS_DIR", str(d1))
    import asyncio
    p1 = load_overlay_provider()
    monkeypatch.setenv("DUT_PULSE_PLUGINS_DIR", str(d2))
    p2 = load_overlay_provider()
    ov1 = asyncio.get_event_loop().run_until_complete(
        p1.fetch_markers([HostRef(1, "h", None, None)], 0)
    )
    ov2 = asyncio.get_event_loop().run_until_complete(
        p2.fetch_markers([HostRef(1, "h", None, None)], 0)
    )
    assert ov1[1].marker is True and ov2[1].marker is False
```

- [ ] **Step 2: 运行看失败**

Run: `.venv/bin/pytest tests/test_overlay_loader.py -v`
Expected: FAIL（`backend.overlay` 不存在，import error）

- [ ] **Step 3: 写实现** `backend/overlay.py`

```python
"""通用 overlay provider 插件机制(无业务语义)。

仓外 provider 通过 DUT_PULSE_PLUGINS_DIR 提供,为每台 host 附加叠加信息。
本模块只定义契约 + 加载器 + 规范化边界(见 normalize_overlay,Task 1),不含任何业务逻辑。
插件与本进程同权限运行:"仓外"是代码组织边界,不是安全边界,按可信代码对待。
"""

from __future__ import annotations

import importlib.util
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable

log = logging.getLogger("dut_pulse.overlay")

_ENTRY_FILENAME = "dut_pulse_overlay.py"


@dataclass(frozen=True)
class HostRef:
    id: int
    hostname: str
    group: str | None
    category: str | None


@dataclass(frozen=True)
class OverlayEntry:
    start_ts: int
    end_ts: int
    label: str
    detail: str


@dataclass(frozen=True)
class HostOverlay:
    marker: bool
    marker_label: str | None
    marker_tooltip: str | None
    entries: list[OverlayEntry] = field(default_factory=list)


@runtime_checkable
class OverlayProvider(Protocol):
    async def fetch_markers(
        self, hosts: list[HostRef], now_ts: int
    ) -> dict[int, HostOverlay]: ...

    async def fetch_host(self, host: HostRef, now_ts: int) -> HostOverlay | None: ...


def load_overlay_provider() -> OverlayProvider | None:
    """从 DUT_PULSE_PLUGINS_DIR 加载 provider;失败一律返回 None,绝不抛出。

    用 importlib.util.spec_from_file_location + 唯一 module name 加载,
    不修改 sys.path、不被 sys.modules 缓存污染(换目录可拿到新 provider)。
    """
    plugins_dir = os.environ.get("DUT_PULSE_PLUGINS_DIR", "").strip()
    if not plugins_dir:
        log.debug("overlay provider not configured (DUT_PULSE_PLUGINS_DIR unset)")
        return None

    entry = Path(plugins_dir) / _ENTRY_FILENAME
    try:
        resolved = entry.resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"overlay entry not found: {resolved}")
        # 唯一 module name(基于绝对路径),避免 sys.modules 缓存复用旧模块。
        mod_name = "dut_pulse_overlay_" + str(abs(hash(str(resolved))))
        spec = importlib.util.spec_from_file_location(mod_name, resolved)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot create spec for {resolved}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        get_provider = getattr(module, "get_provider", None)
        if not callable(get_provider):
            raise AttributeError("plugin has no callable get_provider()")
        provider = get_provider()
        log.info("overlay provider loaded from %s", resolved)
        return provider
    except Exception as exc:
        log.warning("overlay provider configured but failed to load: %r", exc)
        return None
```

- [ ] **Step 4: 运行看通过**

Run: `.venv/bin/pytest tests/test_overlay_loader.py -v`
Expected: PASS（4 tests）

- [ ] **Step 5: lint + commit**

```bash
.venv/bin/ruff check backend/overlay.py tests/test_overlay_loader.py
.venv/bin/ruff format backend/overlay.py tests/test_overlay_loader.py
git add backend/overlay.py tests/test_overlay_loader.py
git commit -m "feat(overlay): add provider protocol + importlib loader"
```

---

### Task 1: overlay 规范化边界（fail-open）

**Goal:** 在 `backend/overlay.py` 加 `normalize_overlay`，把 provider 的原始返回校验+转成纯 JSON 类型、按 start_ts 排序、设上限，任何畸形输入都不抛出。

**Files:**
- Modify: `backend/overlay.py`
- Test: `tests/test_overlay_normalize.py`

**Acceptance Criteria:**
- [ ] 正常 `HostOverlay` → dict `{marker, marker_label, marker_tooltip, entries:[...]}`，entries 按 `start_ts` 升序。
- [ ] `end_ts < start_ts` 的 entry 被丢弃。
- [ ] 非 dataclass / 缺字段 / 非整数时间 / 不可序列化对象 → 返回 `None`（该 host 无 overlay），不抛出。
- [ ] entries 条数超上限被截断，label/detail 超长被截断。
- [ ] 输出只含 `bool|str|int|list|dict|None`。

**Verify:** `.venv/bin/pytest tests/test_overlay_normalize.py -v` → all PASS

**Steps:**

- [ ] **Step 1: 写失败测试** `tests/test_overlay_normalize.py`

```python
from backend.overlay import HostOverlay, OverlayEntry, normalize_overlay


def test_normal_sorted():
    ov = HostOverlay(
        marker=True, marker_label="alice", marker_tooltip="t",
        entries=[
            OverlayEntry(200, 300, "b", "d2"),
            OverlayEntry(100, 150, "a", "d1"),
        ],
    )
    out = normalize_overlay(ov)
    assert out["marker"] is True
    assert out["marker_label"] == "alice"
    assert [e["start_ts"] for e in out["entries"]] == [100, 200]  # 升序


def test_drops_bad_range():
    ov = HostOverlay(marker=False, marker_label=None, marker_tooltip=None,
                     entries=[OverlayEntry(300, 100, "x", "y")])  # end<start
    out = normalize_overlay(ov)
    assert out["entries"] == []


def test_malformed_returns_none():
    assert normalize_overlay(object()) is None          # 非 dataclass
    assert normalize_overlay({"marker": True}) is None   # dict 不是 HostOverlay


def test_bounds_truncate():
    entries = [OverlayEntry(i, i + 1, "x" * 500, "y" * 500) for i in range(200)]
    ov = HostOverlay(marker=True, marker_label="l", marker_tooltip=None, entries=entries)
    out = normalize_overlay(ov)
    assert len(out["entries"]) <= 64            # 条数上限
    assert len(out["entries"][0]["label"]) <= 200  # 文案上限
```

- [ ] **Step 2: 运行看失败**

Run: `.venv/bin/pytest tests/test_overlay_normalize.py -v`
Expected: FAIL（`normalize_overlay` 未定义）

- [ ] **Step 3: 写实现（追加到 `backend/overlay.py` 末尾）**

```python
_MAX_ENTRIES = 64
_MAX_TEXT = 200


def _clean_text(v: object) -> str | None:
    if v is None:
        return None
    if not isinstance(v, str):
        return None
    return v[:_MAX_TEXT]


def normalize_overlay(raw: object) -> dict | None:
    """把 provider 返回的 HostOverlay 校验+转成纯 JSON dict;任何畸形输入返回 None,不抛出。

    输出仅含 bool|str|int|list|dict|None。entries 按 start_ts 升序、丢弃 end<start、设上限。
    """
    try:
        if not isinstance(raw, HostOverlay):
            return None
        entries_out: list[dict] = []
        for e in raw.entries or []:
            if not isinstance(e, OverlayEntry):
                continue
            if not isinstance(e.start_ts, int) or not isinstance(e.end_ts, int):
                continue
            if e.end_ts < e.start_ts:
                continue
            label = _clean_text(e.label)
            detail = _clean_text(e.detail)
            if label is None or detail is None:
                continue
            entries_out.append(
                {"start_ts": e.start_ts, "end_ts": e.end_ts, "label": label, "detail": detail}
            )
        entries_out.sort(key=lambda d: (d["start_ts"], d["end_ts"]))
        entries_out = entries_out[:_MAX_ENTRIES]
        return {
            "marker": bool(raw.marker),
            "marker_label": _clean_text(raw.marker_label),
            "marker_tooltip": _clean_text(raw.marker_tooltip),
            "entries": entries_out,
        }
    except Exception:
        return None
```

- [ ] **Step 4: 运行看通过**

Run: `.venv/bin/pytest tests/test_overlay_normalize.py -v`
Expected: PASS（4 tests）

- [ ] **Step 5: lint + commit**

```bash
.venv/bin/ruff check backend/overlay.py tests/test_overlay_normalize.py
.venv/bin/ruff format backend/overlay.py tests/test_overlay_normalize.py
git add backend/overlay.py tests/test_overlay_normalize.py
git commit -m "feat(overlay): add fail-open normalize_overlay boundary"
```

---

### Task 2: 后端接入点（lifespan + 两个路由拌入 overlay）

**Goal:** 在 `backend/app.py` 的 lifespan 加载 provider，在 `/api/hosts` 和 `/api/hosts/{id}` 用 fail-open + wait_for 拌入可选 `overlay` 字段。

**Files:**
- Modify: `backend/app.py`（lifespan `~47`、list_hosts return `~404-429`、get_host return `~659-678`）
- Test: `tests/test_app_overlay.py`

**Acceptance Criteria:**
- [ ] lifespan 里 `app.state.overlay = load_overlay_provider()`。
- [ ] provider 注入后 `/api/hosts` 每个 host 项含 `overlay`，`/api/hosts/{id}` 顶层含 `overlay`（与 `host`/`kpi` 同级）。
- [ ] `app.state.overlay=None` → 两个响应都不含 `overlay` 字段（回归现状）。
- [ ] provider 抛错 / 超时 / 返回畸形 → 响应不含该 host overlay 且主数据完整、状态 200。
- [ ] 超时时长读 `DUT_PULSE_OVERLAY_TIMEOUT_SEC`，默认 1.0。

**Verify:** `.venv/bin/pytest tests/test_app_overlay.py -v` → all PASS

**Steps:**

- [ ] **Step 1: 写失败测试** `tests/test_app_overlay.py`（沿用 `tests/test_app_hosts_filters.py` 的 `FakePool` 注入模式；overlay 用 `app.state.overlay` 直接注入 fake，不经加载器）

```python
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from backend.app import create_app
from backend.overlay import HostOverlay, OverlayEntry


class _FakeConn:
    """最小 fake:list/detail 路由跑通所需的 fetch/fetchval/fetchrow。"""
    async def fetch(self, sql, *a):
        s = sql.lower()
        if "count(" in s:
            return []
        if sql.strip().startswith("SELECT h.*"):  # host 列表
            return [
                {"id": 1, "hostname": "R0A", "ssh_target": "root@ip", "jump_target": None,
                 "category": "emu", "group_name": "Z3", "tags": [], "enabled": True,
                 "notes": None, "latest_ts": None, "latest_state": "FREE",
                 "latest_reachable": True, "latest_load_5m": 0, "latest_nproc": 8,
                 "latest_load_ratio": 0, "latest_cpu_idle_pct": 100,
                 "latest_disk_root_pct": 10, "latest_mem_used_pct": 20,
                 "latest_active_users": 0, "latest_min_idle_sec": None,
                 "latest_top_user": None, "latest_top_user_from": None}
            ]
        return []

    async def fetchval(self, sql, *a):
        if "count(" in sql.lower():
            return 1
        return None

    async def fetchrow(self, sql, *a):
        if sql.strip().startswith("SELECT * FROM hosts"):
            return {"id": 1, "hostname": "R0A", "ssh_target": "root@ip", "jump_target": None,
                    "category": "emu", "group_name": "Z3", "tags": [], "enabled": True,
                    "notes": None}
        return None


class _Acquire:
    async def __aenter__(self): return _FakeConn()
    async def __aexit__(self, *a): return False


class FakePool:
    def acquire(self): return _Acquire()


class _GoodProvider:
    async def fetch_markers(self, hosts, now_ts):
        return {h.id: HostOverlay(marker=True, marker_label="alice",
                marker_tooltip="proj", entries=[]) for h in hosts}
    async def fetch_host(self, host, now_ts):
        return HostOverlay(marker=True, marker_label="alice", marker_tooltip="proj",
                entries=[OverlayEntry(100, 200, "alice", "proj · x")])


class _BoomProvider:
    async def fetch_markers(self, hosts, now_ts): raise RuntimeError("boom")
    async def fetch_host(self, host, now_ts): raise RuntimeError("boom")


def _make(provider):
    app = create_app("postgres://unused")
    app.state.repo = SimpleNamespace(pool=FakePool())
    app.state.overlay = provider
    return app


@pytest.fixture
def anyio_backend(): return "asyncio"


async def _get(app, url):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        return await c.get(url)


@pytest.mark.anyio
async def test_list_with_overlay():
    r = await _get(_make(_GoodProvider()), "/api/hosts?limit=10")
    assert r.status_code == 200
    h = r.json()["hosts"][0]
    assert h["overlay"]["marker"] is True and h["overlay"]["marker_label"] == "alice"


@pytest.mark.anyio
async def test_list_no_provider_no_field():
    r = await _get(_make(None), "/api/hosts?limit=10")
    assert r.status_code == 200
    assert "overlay" not in r.json()["hosts"][0]


@pytest.mark.anyio
async def test_list_provider_boom_still_200():
    r = await _get(_make(_BoomProvider()), "/api/hosts?limit=10")
    assert r.status_code == 200
    assert "overlay" not in r.json()["hosts"][0]


@pytest.mark.anyio
async def test_detail_with_overlay_toplevel():
    r = await _get(_make(_GoodProvider()), "/api/hosts/1")
    assert r.status_code == 200
    body = r.json()
    assert body["overlay"]["entries"][0]["label"] == "alice"  # 顶层,非 body["host"]
```

- [ ] **Step 2: 运行看失败**

Run: `.venv/bin/pytest tests/test_app_overlay.py -v`
Expected: FAIL（响应无 `overlay`）

- [ ] **Step 3a: lifespan 加载 provider**（`backend/app.py` 约 47 行，`app.state.repo = repo` 之后）

```python
        app.state.repo = repo
        log.info("lifespan: repo initialized (%s)", type(repo).__name__)

        from backend.overlay import load_overlay_provider

        app.state.overlay = load_overlay_provider()
```

- [ ] **Step 3b: 加一个模块级 helper**（`backend/app.py`，紧邻其它 import 之后的模块顶部）

```python
async def _apply_overlay_markers(app, host_dicts, now_ts):
    """给 host 列表 fail-open 拌 overlay.marker。app.state.overlay 为 None 时不动。"""
    provider = getattr(app.state, "overlay", None)
    if provider is None:
        return
    import asyncio

    from backend.overlay import HostRef, normalize_overlay

    timeout = float(os.environ.get("DUT_PULSE_OVERLAY_TIMEOUT_SEC", "1.0"))
    try:
        refs = [
            HostRef(id=h["id"], hostname=h["hostname"], group=h["group"], category=h["category"])
            for h in host_dicts
        ]
        raw = await asyncio.wait_for(provider.fetch_markers(refs, now_ts), timeout)
        for h in host_dicts:
            ov = normalize_overlay(raw.get(h["id"])) if isinstance(raw, dict) else None
            if ov is not None:
                h["overlay"] = ov
    except Exception as exc:
        log.warning("overlay fetch_markers failed: %r", exc)


async def _fetch_overlay_host(app, ref, now_ts):
    """详情页 fail-open 拿单 host overlay dict;失败返回 None。"""
    provider = getattr(app.state, "overlay", None)
    if provider is None:
        return None
    import asyncio

    from backend.overlay import normalize_overlay

    timeout = float(os.environ.get("DUT_PULSE_OVERLAY_TIMEOUT_SEC", "1.0"))
    try:
        raw = await asyncio.wait_for(provider.fetch_host(ref, now_ts), timeout)
        return normalize_overlay(raw)
    except Exception as exc:
        log.warning("overlay fetch_host failed: %r", exc)
        return None
```

- [ ] **Step 3c: list_hosts 拌入**（`backend/app.py` 约 423 行，`return {...}` 之前）

```python
        await _apply_overlay_markers(app, hosts_out, now)
        return {
            "hosts": hosts_out,
            "total": total,
            "window": window,
            "limit": limit,
            "offset": offset,
        }
```

- [ ] **Step 3d: get_host 拌入**（`backend/app.py` 约 659 行，构造 `result` 后、return 前）

```python
        from backend.overlay import HostRef

        result: dict[str, Any] = {
            "host": {
                "id": d["id"],
                "hostname": d["hostname"],
                "ssh_target": d["ssh_target"],
                "jump_target": d.get("jump_target"),
                "category": d.get("category"),
                "group": d.get("group_name"),
                "tags": tags_v,
                "enabled": bool(d.get("enabled")),
                "notes": d.get("notes"),
                "state": cur_state,
                "stale": stale,
            },
            "kpi": kpi,
            "reasons": reasons,
            "timeline": timeline,
            "sessions": sessions,
            "buckets": buckets_out,
        }
        _ov = await _fetch_overlay_host(
            app,
            HostRef(id=d["id"], hostname=d["hostname"], group=d.get("group_name"),
                    category=d.get("category")),
            now,
        )
        if _ov is not None:
            result["overlay"] = _ov
        return result
```

- [ ] **Step 4: 运行看通过**

Run: `.venv/bin/pytest tests/test_app_overlay.py -v`
Expected: PASS（4 tests）

- [ ] **Step 5: 回归 + lint + commit**

```bash
.venv/bin/pytest tests/test_app_hosts_filters.py tests/test_app_host_detail_buckets.py -v
.venv/bin/ruff check backend/app.py tests/test_app_overlay.py
.venv/bin/ruff format backend/app.py tests/test_app_overlay.py
git add backend/app.py tests/test_app_overlay.py
git commit -m "feat(overlay): inject overlay into /api/hosts and /api/hosts/{id}"
```

---

### Task 3: 前端类型 + StateBadge 标记点

**Goal:** `types.ts` 加可选 `HostOverlay` 类型，`StateBadge` 加 overlay 标记点（与状态色点视觉区分）+ tooltip，`HostRow` 透传。

**Files:**
- Modify: `frontend/src/types.ts`（加类型 + `HostListItem.overlay?`）
- Modify: `frontend/src/components/ui/StateBadge.tsx`
- Modify: `frontend/src/components/HostRow.tsx:231`
- Test: `frontend/src/components/ui/ui.test.tsx`（追加 StateBadge overlay 用例）

**Acceptance Criteria:**
- [ ] `types.ts` 有 `OverlayEntry` / `HostOverlay`，`HostListItem` 加 `overlay?: HostOverlay`。
- [ ] `StateBadge` 有 `overlay?` prop；`overlay.marker===true` → 渲染标记点（`data-testid="overlay-marker"`）且 `title` 含 `marker_label`。
- [ ] `marker=false` / 无 overlay → 无 `overlay-marker`。
- [ ] 标记点与现有状态色点位置/样式区分。

**Verify:** `cd frontend && npm test -- --run src/components/ui/ui.test.tsx` → PASS

**Steps:**

- [ ] **Step 1: 写失败测试**（追加到 `frontend/src/components/ui/ui.test.tsx` 的 `describe("StateBadge")` 内）

```tsx
  it("renders overlay marker with tooltip when marker=true", () => {
    render(
      <StateBadge
        state="FREE"
        overlay={{ marker: true, marker_label: "alice", marker_tooltip: "proj" }}
      />,
    );
    const marker = screen.getByTestId("overlay-marker");
    expect(marker).toBeInTheDocument();
    expect(marker.getAttribute("title")).toContain("alice");
  });

  it("renders no overlay marker when marker=false or absent", () => {
    render(<StateBadge state="FREE" overlay={{ marker: false }} />);
    expect(screen.queryByTestId("overlay-marker")).toBeNull();
    render(<StateBadge state="FREE" />);
    expect(screen.queryByTestId("overlay-marker")).toBeNull();
  });
```

- [ ] **Step 2: 运行看失败**

Run: `cd frontend && npm test -- --run src/components/ui/ui.test.tsx`
Expected: FAIL（`overlay` prop 不存在 / 无 `overlay-marker`）

- [ ] **Step 3a: `types.ts` 加类型**（文件顶部 `State` 定义之后）

```ts
export interface OverlayEntry {
  start_ts: number;
  end_ts: number;
  label: string;
  detail: string;
}

export interface HostOverlay {
  marker: boolean;
  marker_label?: string | null;
  marker_tooltip?: string | null;
  entries?: OverlayEntry[];
}
```

并在 `HostListItem` 接口内加一行：

```ts
  overlay?: HostOverlay;
```

- [ ] **Step 3b: `StateBadge.tsx` 加标记点**

改 import 和 Props：

```tsx
import type { State, HostOverlay } from "../../types";
import { stateLabel } from "../../lib/states";

interface Props {
  state: State;
  stale?: boolean;
  overlay?: HostOverlay;
}
```

改函数签名与渲染（在 `{stateLabel(state)}` 之后、`stale` 那段之前插入标记点）：

```tsx
export function StateBadge({ state, stale = false, overlay }: Props) {
```

```tsx
      {stateLabel(state)}
      {overlay?.marker && (
        <span
          data-testid="overlay-marker"
          title={
            overlay.marker_label
              ? overlay.marker_tooltip
                ? `${overlay.marker_label} · ${overlay.marker_tooltip}`
                : overlay.marker_label
              : "已预约"
          }
          className="ml-1 w-1.5 h-1.5 rounded-full ring-1 ring-white/60 bg-accent cursor-help"
        />
      )}
      {stale && <span className="ml-1 text-fg-subtle text-[9px]">·沉寂</span>}
```

- [ ] **Step 3c: `HostRow.tsx:231` 透传 overlay**

```tsx
      <td className="px-3 py-1.5"><StateBadge state={host.state} stale={host.stale} overlay={host.overlay} /></td>
```

- [ ] **Step 4: 运行看通过**

Run: `cd frontend && npm test -- --run src/components/ui/ui.test.tsx`
Expected: PASS（含新增 2 用例 + 原有）

- [ ] **Step 5: 构建校验 + commit**

```bash
cd frontend && npm run build   # tsc -b 通过(类型无误)
cd .. && git add frontend/src/types.ts frontend/src/components/ui/StateBadge.tsx frontend/src/components/HostRow.tsx frontend/src/components/ui/ui.test.tsx
git commit -m "feat(overlay): StateBadge overlay marker + type"
```

---

### Task 4: 前端详情页 OverlayEntries 区块

**Goal:** 新建通用 `OverlayEntries` 组件渲染 `overlay.entries` 条目列表，插入 `HostDetailPage` 的 timeline 与 sessions 之间，`HostDetail` 类型加顶层 `overlay?`。

**Files:**
- Create: `frontend/src/components/OverlayEntries.tsx`
- Create: `frontend/src/components/OverlayEntries.test.tsx`
- Modify: `frontend/src/types.ts`（`HostDetail` 加 `overlay?: HostOverlay`）
- Modify: `frontend/src/pages/HostDetailPage.tsx`（在 `StateTimeline` 与 `SessionTable` 间插入，读 `q.data.overlay`）

**Acceptance Criteria:**
- [ ] `OverlayEntries` 给定 entries → 渲染每条（label + detail + 时段），按输入顺序（后端已排好）。
- [ ] entries 为空 / undefined → 组件返回 null，不渲染任何 DOM（`data-testid="overlay-entries"` 不存在）。
- [ ] `HostDetail` 类型有顶层 `overlay?: HostOverlay`。
- [ ] `HostDetailPage` 从 `q.data.overlay` 传入。

**Verify:** `cd frontend && npm test -- --run src/components/OverlayEntries.test.tsx` → PASS

**Steps:**

- [ ] **Step 1: 写失败测试** `frontend/src/components/OverlayEntries.test.tsx`

```tsx
import { render, screen } from "@testing-library/react";
import { OverlayEntries } from "./OverlayEntries";

describe("OverlayEntries", () => {
  it("renders entries in given order", () => {
    render(
      <OverlayEntries
        overlay={{
          marker: true,
          entries: [
            { start_ts: 100, end_ts: 200, label: "alice", detail: "projA · x" },
            { start_ts: 300, end_ts: 400, label: "bob", detail: "projB · y" },
          ],
        }}
      />,
    );
    expect(screen.getByTestId("overlay-entries")).toBeInTheDocument();
    const items = screen.getAllByTestId("overlay-entry");
    expect(items).toHaveLength(2);
    expect(items[0].textContent).toContain("alice");
    expect(items[1].textContent).toContain("bob");
  });

  it("renders nothing when empty or undefined", () => {
    const { container: c1 } = render(<OverlayEntries overlay={{ marker: false, entries: [] }} />);
    expect(c1.querySelector('[data-testid="overlay-entries"]')).toBeNull();
    const { container: c2 } = render(<OverlayEntries overlay={undefined} />);
    expect(c2.querySelector('[data-testid="overlay-entries"]')).toBeNull();
  });
});
```

- [ ] **Step 2: 运行看失败**

Run: `cd frontend && npm test -- --run src/components/OverlayEntries.test.tsx`
Expected: FAIL（组件不存在）

- [ ] **Step 3a: 新建 `frontend/src/components/OverlayEntries.tsx`**

```tsx
import type { HostOverlay } from "../types";

interface Props {
  overlay?: HostOverlay;
}

function fmtRange(startTs: number, endTs: number): string {
  const f = (t: number) =>
    new Date(t * 1000).toLocaleString("zh-CN", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  return `${f(startTs)} – ${f(endTs)}`;
}

/** 通用 overlay 条目区块(无业务语义):有条目才渲染,顺序由后端决定。 */
export function OverlayEntries({ overlay }: Props) {
  const entries = overlay?.entries ?? [];
  if (entries.length === 0) return null;
  return (
    <section
      data-testid="overlay-entries"
      className="rounded-lg border border-border bg-surface-1 p-3"
    >
      <ul className="flex flex-col gap-1.5">
        {entries.map((e, i) => (
          <li
            key={`${e.start_ts}-${i}`}
            data-testid="overlay-entry"
            className="flex items-baseline gap-2 font-mono text-sm"
          >
            <span className="text-fg font-semibold">{e.label}</span>
            <span className="text-fg-muted">{e.detail}</span>
            <span className="text-fg-subtle text-[11px] ml-auto tabular-nums">
              {fmtRange(e.start_ts, e.end_ts)}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
```

- [ ] **Step 3b: `types.ts` 给 `HostDetail` 加顶层 `overlay?`**（在 `HostDetail` 接口内加一行）

```ts
  overlay?: HostOverlay;
```

- [ ] **Step 3c: `HostDetailPage.tsx` 插入组件**

在 import 区加：

```tsx
import { OverlayEntries } from "../components/OverlayEntries";
```

在 `<StateTimeline ... />`（约 84 行）与 `<SessionTable ... />`（约 90 行）之间插入：

```tsx
          <OverlayEntries overlay={q.data.overlay} />
```

- [ ] **Step 4: 运行看通过**

Run: `cd frontend && npm test -- --run src/components/OverlayEntries.test.tsx`
Expected: PASS（2 tests）

- [ ] **Step 5: 全量前端测试 + 构建 + commit**

```bash
cd frontend && npm test -- --run && npm run build
cd .. && git add frontend/src/components/OverlayEntries.tsx frontend/src/components/OverlayEntries.test.tsx frontend/src/types.ts frontend/src/pages/HostDetailPage.tsx
git commit -m "feat(overlay): detail page OverlayEntries block"
```

---

## Self-Review

**Spec coverage：**
- 通用契约 `backend/overlay.py`（HostRef/OverlayEntry/HostOverlay/Protocol）→ Task 0 ✓
- importlib 加载器不污染 sys.path + 可见性 log + 信任边界 → Task 0 ✓
- fail-open 规范化边界（校验/纯 JSON/排序/上限）→ Task 1 ✓
- lifespan 加载 + 两路由拌入 + wait_for 超时 + 可配超时 → Task 2 ✓
- 前端类型 + StateBadge 标记点（与状态点区分）+ 透传 → Task 3 ✓
- 详情页 OverlayEntries + 顶层 `q.data.overlay` 读取 → Task 4 ✓
- provider=None 回归现状 → Task 2 测试覆盖 ✓
- 依赖交付方式（私有 package 装 venv）→ 属仓外 provider 职责，本仓不实现（spec 已注明），无对应任务 ✓

**Placeholder scan：** 无 TODO/占位；每个 code step 都有完整代码。

**Type consistency：** `HostOverlay`/`OverlayEntry` 字段前后端一致（`marker/marker_label/marker_tooltip/entries`，entry 为 `start_ts/end_ts/label/detail`）；`normalize_overlay` 输出 dict 结构与前端类型一致；`load_overlay_provider` / `normalize_overlay` 命名跨任务一致。

**说明：** 仓外 provider 的实现（映射规则、预约接口、缓存 single-flight）不在本计划范围——它在仓外，本计划只交付公开仓的通用机制。
