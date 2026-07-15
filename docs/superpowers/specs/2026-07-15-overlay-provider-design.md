# 通用 Overlay 插件机制（Pluggable Overlay Provider）

> 状态：设计已确认，待写实现计划
> 日期：2026-07-15

## 目标

为 dut-pulse 提供一个**通用、可选、无业务语义**的扩展点，允许部署方在**不修改本仓源码、不将任何业务逻辑写入本仓**的前提下，为每台 host 附加一层"叠加信息"（overlay），并在前端展示：

- **首页主机列表**：为命中的 host 在状态徽章（`StateBadge`）上叠一个**小圆点**标记，hover 显示一行主文案 + 补充文案。
- **主机详情页**：新增一个通用条目区块，列出该 host 的若干 overlay 条目（带时间段 + 文案），按时间排序。

本仓只实现"如何加载 provider、如何把 provider 结果拌进 API、如何在前端渲染通用结构"。**overlay 里具体是什么信息、数据从哪来、如何映射，全部由仓外 provider 决定**。未配置 provider 时，本功能完全不存在，所有接口与 UI 行为与现状零差异。

> 具体的业务型 provider（数据源、凭证、映射规则、文案）实现与其设计文档均**位于本仓之外**，不在此 spec 范围内。

## 通用契约（`backend/overlay.py`）

无任何业务词汇，只有 `overlay / marker / entry`。

```python
@dataclass(frozen=True)
class HostRef:
    id: int
    hostname: str
    group: str | None
    category: str | None

@dataclass(frozen=True)
class OverlayEntry:
    start_ts: int          # epoch 秒
    end_ts: int
    label: str             # 条目主文案
    detail: str            # 条目补充文案

@dataclass(frozen=True)
class HostOverlay:
    marker: bool                    # 首页：圆点是否亮
    marker_label: str | None        # 圆点 hover 主文案
    marker_tooltip: str | None      # 圆点 hover 补充文案
    entries: list[OverlayEntry]     # 详情页：条目列表

class OverlayProvider(Protocol):
    async def fetch_markers(self, hosts: list[HostRef], now_ts: int) -> dict[int, HostOverlay]:
        """列表页用：返回每个 host 的 marker（entries 可为空）。"""
    async def fetch_host(self, host: HostRef, now_ts: int) -> HostOverlay | None:
        """详情页用：返回单 host 的 marker + entries。"""
```

## 加载器（`backend/overlay.py`）

`load_overlay_provider() -> OverlayProvider | None`

- 读环境变量 `DUT_PULSE_PLUGINS_DIR`；未设置 → 返回 `None`（功能不存在）。
- 把该目录加入 `sys.path`，import 约定入口模块 `dut_pulse_overlay`，调用其 `get_provider()`。
- **加载可见性（修 codex #3）**：加载结果必须**显式 log**：
  - 成功：`log.info("overlay provider loaded from %s", dir)`。
  - `DUT_PULSE_PLUGINS_DIR` 已设置但 import / `get_provider()` 失败：`log.warning("overlay provider configured but failed to load: %r", exc)` —— 即"配置了却没加载成功"必须是**显眼告警**，不能和"未配置"一样静默，避免生产环境功能神秘消失（典型如 provider 依赖缺失 `ModuleNotFoundError`）。
  - 未配置：`log.debug(...)` 即可。
- 无论何种失败都返回 `None`，绝不阻断主服务启动。

> **provider 依赖交付方式（修 codex #3）**：仓外 provider 应做成**自带依赖的私有 Python package，安装进 dut-pulse 运行 venv**（而非仅靠 `sys.path` 加目录、依赖恰好可用）。本仓不为业务 provider 添加任何运行时依赖。

## 接入点（`backend/app.py`）

- lifespan 中 `app.state.overlay = load_overlay_provider()`。
- `GET /api/hosts`：算完 heatmap 后，若 `overlay` 存在，构造 `HostRef` 列表（`id/hostname/group/category` 均已在现有查询的 `h.*` 中，见 `backend/app.py` 列表查询），`await overlay.fetch_markers(refs, now_ts)`，用 `asyncio.wait_for` 加超时保护；把每个 host 的 `{marker, marker_label, marker_tooltip}` 拌进响应的可选顶层 `overlay` 字段（挂在每个 `HostListItem` 上）。
- `GET /api/hosts/{id}`：调 `overlay.fetch_host(ref, now_ts)`，同样超时保护；结果拌进 **`HostDetail` 的顶层 `overlay` 字段**（修 codex #2：固定为顶层 `response.overlay`，**不是** `response.host.overlay`；前端读 `q.data.overlay`）。
- provider 抛错 / 超时 → `log.warning` 并跳过，主响应照常返回、不含 overlay。
- provider 为 `None` → 响应**不出现** `overlay` 字段，前后端行为与现状一致。

## 前端（通用渲染器）

`frontend/src/types.ts` 新增（全部可选，向后兼容）：

```ts
export interface OverlayEntry { start_ts: number; end_ts: number; label: string; detail: string; }
export interface HostOverlay {
  marker: boolean;
  marker_label?: string | null;
  marker_tooltip?: string | null;
  entries?: OverlayEntry[];
}
// HostListItem 增加   overlay?: HostOverlay
// HostDetail   顶层增加 overlay?: HostOverlay   (与 host/kpi/timeline 同级)
```

- **`StateBadge`**：新增可选 `overlay?: HostOverlay` prop。`overlay?.marker === true` 时在徽章内叠一个小圆点标记，`title` / tooltip 显示 `marker_label`（+ `marker_tooltip`）。无 overlay 或 `marker=false` → 与现状一致。`HostRow` 把 `host.overlay` 透传给 `StateBadge`。
- **详情页条目区块**：新增通用组件 `OverlayEntries`（命名保持中性、无业务语义），读 `overlay.entries` 渲染条目列表（时段 + `label` + `detail`）。`entries` 为空或无 overlay → 不渲染。放在 `HostDetailPage` 的 `StateTimeline` 与 `SessionTable` 之间；页面从 `q.data.overlay` 读取（修 codex #2）。

## 对 provider 实现的约束（本仓不实现，但契约要求）

- **不得阻塞事件循环**：`fetch_*` 为 async，若内部需要网络/IO，须用异步客户端或线程池。
- **缓存 + single-flight（修 codex #4）**：provider 若访问外部数据源，须自带缓存；缓存过期刷新须用 `asyncio.Lock` / 共享 refresh task 做 single-flight，避免 TTL 到期瞬间多个并发请求（首页 30s 轮询 + 多客户端 + 详情页 30s 刷新）同时打外部源。刷新失败应保留旧快照，不得覆盖为空。
- **有界**：`fetch_markers` 接收整页 host 列表，一次性返回，避免 N+1。

## 错误处理

| 场景 | 行为 |
|---|---|
| 未配置 `DUT_PULSE_PLUGINS_DIR` | provider=None，功能不存在，行为同现状 |
| 配置了但加载失败（如依赖缺失） | provider=None + **显眼 warning**，功能不存在 |
| 单次 `fetch_*` 超时/抛错 | log warning，该次响应不带 overlay，主数据正常 |

## 测试（本仓）

- **加载器**：无 `DUT_PULSE_PLUGINS_DIR` → None（无 warning）；配置了但 import 抛错 → None + warning；正常 fake provider 目录 → 返回 provider。用临时 fake provider 目录，不连外部。
- **接入点**：注入 fake provider → `/api/hosts` 每项含 `overlay`、`/api/hosts/{id}` 顶层含 `overlay`；provider=None → 响应无 `overlay` 字段（回归现状）。超时/抛错的 fake provider → 响应无 overlay 且主数据完整。
- **前端**：`StateBadge` 给定 `overlay.marker=true` → 断言圆点 + tooltip 文案，`marker=false`/无 overlay → 无圆点；`OverlayEntries` 给定 entries → 断言条目渲染，空 → 不渲染；详情页从 `q.data.overlay` 读取。

## YAGNI / 明确不做

- 不在热力条格子上叠加时间区间色带。
- 不引入新数据库表；overlay 由 provider 实时提供。
- 本仓不含任何具体数据源 / 映射 / 业务词汇；不为业务 provider 加运行时依赖。
- overlay 不做历史回溯语义；`marker` 的具体含义由 provider 定义，本仓不关心。
