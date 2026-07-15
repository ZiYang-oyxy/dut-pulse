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
- **加载方式（不污染 `sys.path`）**：用 `importlib.util.spec_from_file_location` 从 `${DUT_PULSE_PLUGINS_DIR}/dut_pulse_overlay.py` 直接加载，module name 用**基于绝对路径生成的唯一名**（避免 `sys.modules` 缓存导致换目录/同进程多 app 时返回旧模块、避免同名包 shadow 或被已装包压过）。加载后调用其 `get_provider()`。**不永久修改全局 `sys.path`**。
  - 若 provider 已按下方"依赖交付方式"装进 venv，可改用 Python entry point group（如 `dut_pulse.overlay`）发现，更成熟。
  - 校验实际解析到的入口文件路径位于配置目录内，log 记录**真实入口路径**而非仅环境变量目录。
- **信任边界**：插件与 dut-pulse **同进程、同权限**运行，可读取进程内 DSN / 环境变量 / 文件。"仓外"是代码组织边界，**不是安全边界**；插件按可信代码对待。
- **加载可见性**：加载结果必须**显式 log**：
  - 成功：`log.info("overlay provider loaded from %s", dir)`。
  - `DUT_PULSE_PLUGINS_DIR` 已设置但 import / `get_provider()` 失败：`log.warning("overlay provider configured but failed to load: %r", exc)` —— 即"配置了却没加载成功"必须是**显眼告警**，不能和"未配置"一样静默，避免生产环境功能神秘消失（典型如 provider 依赖缺失 `ModuleNotFoundError`）。
  - 未配置：`log.debug(...)` 即可。
- 无论何种失败都返回 `None`，绝不阻断主服务启动。

> **provider 依赖交付方式（修 codex #3）**：仓外 provider 应做成**自带依赖的私有 Python package，安装进 dut-pulse 运行 venv**（而非仅靠 `sys.path` 加目录、依赖恰好可用）。本仓不为业务 provider 添加任何运行时依赖。

## 接入点（`backend/app.py`）

- lifespan 中 `app.state.overlay = load_overlay_provider()`。`now_ts` 用请求开始时的 `int(time.time())`，列表与详情各自取一次。
- `GET /api/hosts`：算完 heatmap 后，若 `overlay` 存在，构造 `HostRef` 列表（`id/hostname/group/category` 均已在现有查询的 `h.*` 中），`await overlay.fetch_markers(refs, now_ts)`，`asyncio.wait_for` 加超时；经**规范化边界**（见下）后把每个 host 的 `{marker, marker_label, marker_tooltip}` 拌进响应的可选顶层 `overlay` 字段（挂在每个 `HostListItem` 上）。
- `GET /api/hosts/{id}`：调 `overlay.fetch_host(ref, now_ts)`，同样超时；规范化后拌进 **`HostDetail` 的顶层 `overlay` 字段**（固定为顶层 `response.overlay`，**不是** `response.host.overlay`；前端读 `q.data.overlay`）。单次详情请求只调 `fetch_host`，不会重复调 `fetch_markers`。
- **超时语义（务必写清，非硬隔离）**：`asyncio.wait_for` 只对**协作式、可取消的 async provider** 有效。若进程内插件在 async 里做了**同步阻塞**调用（同步网络/文件/SDK），会冻结事件循环，`wait_for` 定时器也无法触发——这是同进程可信插件的**已接受风险**，不由本机制兜底。真要隔离坏 provider 须走独立进程 / sidecar + 带超时的 IPC（本 spec 不做）。超时时长可配：`DUT_PULSE_OVERLAY_TIMEOUT_SEC`，默认 `1.0`。
- **规范化边界（fail-open，本仓实现）**：`Protocol` / dataclass 无运行时校验，provider 可能成功返回却含坏 key / 非整数时间 / 不可序列化对象 / 错误 `entries` 形态，直接进响应会在 FastAPI 序列化时 500。因此本仓加一个通用 `normalize_overlay(raw, request_host_ids)`：把 provider 输出转成**仅含 `bool|str|int|list|dict|None`** 的新对象；校验 host id 属于本次请求、时间为有限整数且 `end_ts >= start_ts`、文案为字符串；对 entries 条数与文案长度设通用上限防响应膨胀；`entries` 统一按 `start_ts` 排序（见前端段）。`fetch + wait_for + normalize + merge` **全部放同一个 fail-open `try`** 内。
- provider 抛错 / 超时 / 规范化失败 → `log.warning` 并跳过，主响应照常返回、不含 overlay。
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

- **`StateBadge`**：新增可选 `overlay?: HostOverlay` prop。`overlay?.marker === true` 时在徽章内叠一个 overlay 标记点，`title` / tooltip 显示 `marker_label`（+ `marker_tooltip`）。该标记点须与现有**状态色点**（`StateBadge.tsx:52` 那个）**视觉区分**（不同位置/形状/颜色，避免混淆），是独立叠加点。无 overlay 或 `marker=false` → 与现状一致。`HostRow` 把 `host.overlay` 透传给 `StateBadge`。overlay 变化会产生新的 `host` 对象，memoized `HostRow` 正常重渲染。
- **详情页条目区块**：新增通用组件 `OverlayEntries`（命名保持中性、无业务语义），读 `overlay.entries` 渲染条目列表（时段 + `label` + `detail`）。`entries` 为空或无 overlay → 不渲染。放在 `HostDetailPage` 的 `StateTimeline` 与 `SessionTable` 之间；页面从 `q.data.overlay` 读取。
- **排序归属**：`entries` 的顺序由**后端规范化边界**统一固定（按 `start_ts` 排序），前端直接按输入顺序渲染、不再自行排序，保证顺序确定。

## 对 provider 实现的约束（本仓不实现，但契约要求）

- **不得阻塞事件循环**：`fetch_*` 为 async，内部网络/IO 须用异步客户端；同步库须丢线程池（`asyncio.to_thread`）。同步阻塞会冻结事件循环且使上游 `wait_for` 失效——这是同进程可信插件的已接受风险，provider 侧自行避免。
- **缓存 + single-flight**：provider 若访问外部数据源，须自带缓存；缓存过期刷新须用 `asyncio.Lock` / 共享 refresh task 做 single-flight，避免 TTL 到期瞬间多个并发请求（首页 30s 轮询 + 多客户端 + 详情页 30s 刷新）同时打外部源。刷新失败保留旧快照，不覆盖为空。
- **有界**：`fetch_markers` 接收整页 host 列表，一次性返回，避免 N+1。
- **返回值会被规范化**：provider 无需自己保证 JSON 可序列化或 entries 顺序；本仓规范化边界会校验+转换+排序。但 provider 不应依赖此层做业务兜底。

## 错误处理

| 场景 | 行为 |
|---|---|
| 未配置 `DUT_PULSE_PLUGINS_DIR` | provider=None，功能不存在，行为同现状 |
| 配置了但加载失败（如依赖缺失） | provider=None + **显眼 warning**，功能不存在 |
| 单次 `fetch_*` 超时/抛错 | log warning，该次响应不带 overlay，主数据正常 |
| provider 返回畸形/不可序列化/未知 host id | 规范化边界拦截，log warning，该次不带 overlay，主响应仍 200 |

## 测试（本仓）

- **加载器**：无 `DUT_PULSE_PLUGINS_DIR` → None（无 warning）；配置了但入口加载失败 → None + warning；正常 fake provider（临时文件）→ 返回 provider；同进程换目录再加载 → 拿到新 provider（验证不被 `sys.modules` 缓存污染）。不连外部。
- **接入点**：注入 fake provider → `/api/hosts` 每项含 `overlay`、`/api/hosts/{id}` 顶层含 `overlay`；provider=None → 响应无 `overlay` 字段（回归现状）；超时/抛错的 fake provider → 响应无 overlay 且主数据完整、状态 200。
- **规范化边界**：fake provider 返回坏 key / 非整数时间 / `end_ts<start_ts` / 不可序列化对象 / 未知 host id → 主接口仍 200 且该 host 无 overlay；entries 断言按 `start_ts` 有序、条数/文案长度被截断到上限。
- **前端**：`StateBadge` 给定 `overlay.marker=true` → 断言 overlay 标记点 + tooltip 文案且与状态色点视觉区分，`marker=false`/无 overlay → 无标记点；`OverlayEntries` 给定 entries → 断言条目按输入顺序渲染，空 → 不渲染；详情页从 `q.data.overlay` 读取。

## YAGNI / 明确不做

- 不在热力条格子上叠加时间区间色带。
- 不引入新数据库表；overlay 由 provider 实时提供。
- 本仓不含任何具体数据源 / 映射 / 业务词汇；不为业务 provider 加运行时依赖。
- overlay 不做历史回溯语义；`marker` 的具体含义由 provider 定义，本仓不关心。
