# Insights 页 — 利用率排行 + 时段热力 + 周报导出

## 背景

Dashboard 回答的是"**现在**怎么样":每台主机当前 state、近 24h/7d/30d 的色带。但项目的 PG hypertable 已经攒了几个月数据,目前完全没在产品上做"复盘"——

- 谁是这一周最被压榨的机器?谁是长期闲置的可释放候选?
- 整周里哪个时段最紧张、哪个时段最空?
- 一份能拿去 review 会议或月会的"周报"形态汇总。

这些都属于"过去发生了什么"的问题,跟首页"现在怎么样"是两种心智,放一起会让首页爆炸,所以新开 `/insights` 页承载。

## 目标

给 DUT Pulse 增加 **`/insights`** 页,一屏内交付三件套:

1. **全池摘要条**(busy / occupancy / waste / online + 主机数)
2. **时段热力(week×hour)** — 7×24 网格,色深 = 全池平均 occupancy%
3. **利用率排行表** — 多列、可切换排序、支持 facets 筛选

并提供"导出周报"动作 → 生成 Markdown 抽屉,可复制 / 下载。

## 非目标

- 不引入 Timescale continuous aggregate(规模未到、SQL 现算够用,后续慢了再升 — 见决策)。
- 不改 Dashboard 任何现有逻辑,不动 `host_latest`。
- 不做用户自定义时区切换(共用机器场景"现场时间"才有意义,沿用服务器本地时区)。
- 不做 PDF / Excel / CSV 导出(YAGNI,Markdown 一种格式覆盖 review 会场景)。
- 不做"用户画像页"、"详情页 load 曲线"、"全局 state_change 流水查询页"(这些是后续轮次)。
- 不做用户筛选 / 钻取交互(从排行表 row 点进去仍是去现有详情页)。

## 决策摘要

| 维度 | 决策 | 理由 |
|---|---|---|
| 主入口 | 新增 `/insights` 路由,Layout 顶部导航第二项 | 实时(Dashboard)与复盘(Insights)两种心智清楚分开 |
| 排行口径 | 多列表格,默认 `busy_pct desc`,列头点击切换排序 | 单指标会让用户跳页对比;一次给齐 busy/occ/waste/online 横向可比 |
| 利用率分母 | 在线时长(剔除 UNREACH/AUTHFAIL/STALE) | "利用率"不应被失联噪音污染;`online_pct` 单独成列暴露数据质量 |
| 时段热力 | 7×24 网格 = `dow × hour`,色深 = 全池平均 occupancy%(BUSY+OCCUPIED) | 周中节律是共享资源最常见的关心维度 |
| 时区 | 服务器本地(中控机所在 TZ) | 共用机器场景"现场时间"才有意义,跨时区切换会让"周二上午"歧义 |
| 窗口 | 顶部 24h / 7d / 30d 切换器,默认 7d | 与 Dashboard 一致;30d 在 24h 维度上聚合不再展开 24×30 |
| 实现路线 | SQL 现算 + asyncpg,基于 `samples` hypertable + state_changes/sessions/boots | 几十台规模单次查询亚秒;升 CAGG 时只需替换 FROM 表,不返工 |
| 周报格式 | Markdown,抽屉内渲染 + 一键复制 + 下载 .md | 一种格式覆盖 review 会议 / 群消息 / 文档库 |
| facets | 复用 `?category/?group/?tag` filter,与 Dashboard URL 状态分离 | 避免 Insights 切换 facets 影响首页 |

## 架构与数据流

```mermaid
flowchart TB
    subgraph FE[前端 /insights]
      direction TB
      WIN[窗口切换器<br/>24h/7d/30d]
      SUM[摘要条]
      HEAT[时段热力<br/>7x24 grid]
      RANK[利用率排行表<br/>多列可排序]
      EXP[导出周报<br/>Markdown drawer]
    end

    subgraph API[backend/app.py 新增端点]
      direction TB
      EU["/api/insights/utilization"]
      EH["/api/insights/heatmap"]
      ER["/api/insights/report"]
    end

    subgraph CORE[共享聚合核心]
      AGG[insights_sql.py<br/>纯函数 SQL builder]
    end

    subgraph DB[PG + TimescaleDB]
      direction TB
      S[(samples<br/>hypertable)]
      H[(hosts)]
      SC[(state_changes)]
      SE[(sessions)]
      BO[(boots)]
    end

    WIN --> SUM
    WIN --> HEAT
    WIN --> RANK
    EXP -.触发.-> ER

    SUM -->|GET| EU
    HEAT -->|GET| EH
    RANK -->|GET| EU
    EXP -->|GET| ER

    EU --> AGG
    EH --> AGG
    ER --> AGG

    AGG --> S
    AGG --> H
    AGG --> SC
    AGG --> SE
    AGG --> BO

    classDef primary fill:#6C9BD2,stroke:#5B8AC1,color:#fff
    classDef success fill:#7EC699,stroke:#6DB588,color:#fff
    classDef warning fill:#F0C27A,stroke:#DFB169,color:#fff
    classDef grey    fill:#B0B5BD,stroke:#9FA4AC,color:#fff
    class FE primary
    class API success
    class CORE warning
    class DB grey
```

## API 契约

所有端点接受统一查询参数:

- `window`: `24h | 7d | 30d`,默认 `7d`
- `category`, `group`, `tag`(可重复): facet 筛选,沿用现有 hosts 路由的语义
- `q`: hostname 模糊匹配

### `GET /api/insights/utilization`

返回排行表所需的全部数据。

```jsonc
{
  "window": "7d",
  "window_start_ts": 1717113600,
  "window_end_ts": 1717718400,
  "summary": {
    "host_count": 47,
    "busy_pct": 41.2,
    "occupancy_pct": 58.7,
    "waste_pct": 12.4,
    "online_pct": 96.1
  },
  "rows": [
    {
      "host_id": 12,
      "hostname": "dut-shanghai-07",
      "category": "chip-test",
      "group": "shanghai",
      "tags": ["prod"],
      "busy_pct": 92.0,
      "occupancy_pct": 95.1,
      "waste_pct": 3.0,
      "online_pct": 100.0,
      "users_uniq": 4,
      "reboots": 0,
      "top_user": "alice",
      "top_user_session_sec": 213400
    }
  ]
}
```

口径:
- 分母 `online_sec` = 窗口内 `state ∈ {BUSY, OCCUPIED, IDLE_R, FREE}` 的样本数 × `sample_interval_sec`
- 分子各 `*_sec` = 窗口内对应 state 的样本数 × `sample_interval_sec`
- `*_pct` = `*_sec / online_sec * 100`,`online_sec=0` 时所有比例返回 `null`(前端展示为 `—`)
- `online_pct` = `online_sec / window_sec * 100`(分母是窗口实际秒数,不是 online_sec)
- `users_uniq` = 窗口内 `sessions.user` 不同值数;`top_user` = 窗口内累计 session 时长最长的 user(logout_ts 缺省视为 now)
- `reboots` = 窗口内 `boots.boot_ts` 落在窗口内的条数

### `GET /api/insights/heatmap`

```jsonc
{
  "window": "7d",
  "tz": "Asia/Shanghai",
  "cells": [
    { "dow": 1, "hour": 9, "occupancy_pct": 78.2, "sample_count": 4123 },
    /* ... 至多 7×24=168 条 */
  ]
}
```

口径:
- `dow` = `extract(isodow from to_timestamp(ts) at time zone tz)`,1=Mon..7=Sun
- `hour` = `extract(hour from ...)`,0..23
- 每个 cell 的 `occupancy_pct` = (BUSY+OCCUPIED 样本数) / (在线样本数,即非 UNREACH/AUTHFAIL),全池跨主机聚合
- 在 24h 窗口下,`dow` 仅出现 1-2 个值(跨日的话);前端以行展示实际出现的 dow,不强行 7 行

### `GET /api/insights/report`

```jsonc
{
  "window": "7d",
  "generated_ts": 1717718400,
  "markdown": "# DUT Pulse 周报 · 2026-05-30 → 2026-06-06\n\n## 全池摘要..."
}
```

后端直接拼好 Markdown 字符串返回,前端不做模板渲染。内容包含:
1. 标题 + 窗口区间
2. 全池摘要(busy/occupancy/waste/online + 主机数)
3. Top5 最忙(`busy_pct` 降序)
4. Top5 最闲且在线(`busy_pct` 升序,`online_pct >= 50%` 过滤掉长期失联)
5. Top5 失联/拒登(`100 - online_pct` 降序)
6. Top5 重度使用者(累计 session 时长降序,跨主机数)
7. 时段热力 ASCII 简版(用 `░ ▒ ▓ █` 4 级)

## 后端实现:`backend/insights_sql.py`

新建一个文件,内含纯函数(没有 asyncpg 依赖,只生成参数化 SQL + 解析 row dict)以便单测。app.py 路由薄薄一层,只负责 connection 取/参数 sanitize/JSON 组装。

```python
# backend/insights_sql.py
def build_utilization_sql(window_sec: int, where_extra_sql: str, where_args_offset: int) -> str: ...
def build_heatmap_sql(window_sec: int, where_extra_sql: str, where_args_offset: int, tz: str) -> str: ...
def build_users_top_sql(window_sec: int) -> str: ...
def render_report_markdown(window: str, summary: dict, top: dict, heatmap_cells: list) -> str: ...
```

`utilization` SQL 的核心思路(伪 SQL):

```sql
WITH wh AS (
  SELECT id, hostname, category, group_name, tags
  FROM hosts WHERE enabled = TRUE
    AND ($cat::text IS NULL OR category = $cat)
    AND ($grp::text IS NULL OR group_name = $grp)
    AND ($tag::text IS NULL OR tags @> jsonb_build_array($tag))
),
sample_agg AS (
  SELECT host_id,
         COUNT(*) FILTER (WHERE state = 'BUSY')      AS busy_n,
         COUNT(*) FILTER (WHERE state = 'OCCUPIED')  AS occ_n,
         COUNT(*) FILTER (WHERE state = 'IDLE_R')    AS idle_r_n,
         COUNT(*) FILTER (WHERE state = 'FREE')      AS free_n,
         COUNT(*) FILTER (WHERE state IN ('BUSY','OCCUPIED','IDLE_R','FREE')) AS online_n,
         COUNT(*) AS total_n
  FROM samples
  WHERE host_id IN (SELECT id FROM wh)
    AND ts >= $start AND ts < $end
  GROUP BY host_id
),
sess_agg AS (
  SELECT host_id, COUNT(DISTINCT "user") AS users_uniq
  FROM sessions
  WHERE host_id IN (SELECT id FROM wh)
    AND login_ts >= $start AND login_ts < $end
  GROUP BY host_id
),
top_user_agg AS (
  SELECT DISTINCT ON (host_id)
         host_id, "user" AS top_user,
         SUM(LEAST(COALESCE(logout_ts, $end), $end) - GREATEST(login_ts, $start)) AS sess_sec
  FROM sessions
  WHERE host_id IN (SELECT id FROM wh)
    AND login_ts < $end AND COALESCE(logout_ts, $end) > $start
  GROUP BY host_id, "user"
  ORDER BY host_id, sess_sec DESC
),
boot_agg AS (
  SELECT host_id, COUNT(*) AS reboots
  FROM boots
  WHERE host_id IN (SELECT id FROM wh)
    AND boot_ts >= $start AND boot_ts < $end
  GROUP BY host_id
)
SELECT wh.id, wh.hostname, wh.category, wh.group_name, wh.tags,
       sa.busy_n, sa.occ_n, sa.idle_r_n, sa.free_n, sa.online_n, sa.total_n,
       se.users_uniq, ba.reboots, tu.top_user, tu.sess_sec
FROM wh
LEFT JOIN sample_agg sa ON sa.host_id = wh.id
LEFT JOIN sess_agg se ON se.host_id = wh.id
LEFT JOIN top_user_agg tu ON tu.host_id = wh.id
LEFT JOIN boot_agg ba ON ba.host_id = wh.id
ORDER BY wh.hostname;
```

把 sample 数转成秒数:用 `sample_interval_sec`(从 settings 取,默认 300)做线性放大(`busy_sec = busy_n * sample_interval_sec`)。这是估算口径,不强求真实采样间隔精度,因为 ratio 在分子分母同除时 `sample_interval_sec` 自动消掉,真正影响的只是"绝对秒数"展示——而我们前端只展示比例。

`heatmap` SQL:

```sql
SELECT
  EXTRACT(ISODOW FROM (TO_TIMESTAMP(ts) AT TIME ZONE $tz))::int AS dow,
  EXTRACT(HOUR  FROM (TO_TIMESTAMP(ts) AT TIME ZONE $tz))::int AS hour,
  COUNT(*) FILTER (WHERE state IN ('BUSY','OCCUPIED'))                       AS occ_n,
  COUNT(*) FILTER (WHERE state IN ('BUSY','OCCUPIED','IDLE_R','FREE'))       AS online_n
FROM samples s JOIN hosts h ON h.id = s.host_id
WHERE h.enabled = TRUE AND s.ts >= $start AND s.ts < $end
  AND ($cat::text IS NULL OR h.category = $cat)
  /* ... */
GROUP BY dow, hour;
```

前端把 cells 渲染为 7×24 grid,每格 `occupancy_pct = occ_n / online_n * 100`。

## 前端实现

### 路由 / 导航

`frontend/src/App.tsx` 加一行:

```tsx
<Route path="/insights" element={<InsightsPage />} />
```

`Layout.tsx` 导航增加第三项 `Insights`(图标 `BarChart3` from lucide),位于"仪表盘"和"设置"之间。

### 页面结构

`frontend/src/pages/InsightsPage.tsx`:

```
WindowSwitcher + FacetsBar(复用现有 FilterBar 但隐藏 state filter)
  ↓
SummaryStripInsights(4 大数 + 主机数)
  ↓
HeatmapWeekHour(自绘 SVG/CSS grid,7×24,4-level 色阶)
  ↓
UtilizationTable(可排序,行点击跳 /hosts/:id)
  ↓
ExportReportButton → 抽屉里渲染 markdown 字符串
```

新增组件文件(均在 `frontend/src/components/`):

- `InsightsSummary.tsx` — 5 卡片
- `HeatmapWeekHour.tsx` — 网格 + 图例 + tooltip
- `UtilizationTable.tsx` — 表头点击切排序 + 分页(沿用 react-virtual 不必要,数据量小)
- `ReportDrawer.tsx` — 抽屉显示 markdown,内置「复制」「下载」按钮(用现有 Toast 反馈)

### URL 状态

Insights 页的窗口/筛选都进 querystring:`?window=7d&category=...&sort=busy_pct&dir=desc`。刷新/分享不丢状态,但和 Dashboard 的 querystring 解耦(Insights 用 `useSearchParams` 自行管理,不复用 `paramsFromSearch`)。

### API 客户端

`frontend/src/lib/api.ts` 增 3 个函数:`getInsightsUtilization()` / `getInsightsHeatmap()` / `getInsightsReport()`。

`types.ts` 增对应 response 类型。

## 错误与空数据

- `online_sec = 0`(主机整窗口失联):`*_pct` 字段返回 `null`,表格展示 `—`,排序时 null 视为 -∞ 排到末尾
- 0 主机命中 facets:页面显示 `<空状态卡>没有匹配的主机`,不调 utilization/heatmap
- heatmap 单元 `online_n = 0`(那一小时全池都失联):该格用 `bg-border/30` 灰底 + 无数字
- 后端 SQL 异常:返回 500,前端 Toast `生成 Insights 失败,请稍后重试`,组件展示 retry 按钮
- 周报 markdown 在 `host_count = 0` 时只输出标题 + "（窗口内没有可用主机)"

## 测试

后端:

- `tests/test_insights_sql.py` — 纯函数测试(无 PG):`build_utilization_sql` 输出包含必要 CTE 名、参数 placeholder 数、render_report_markdown 包含必要节
- `tests/test_insights_endpoints.py`(用 conftest `pg_dsn` fixture):
  - 灌入 N 台主机 + 已知 state 序列,断言 `busy_pct/occupancy_pct` 数值
  - facets(category/group/tag/q)正确过滤
  - 0 在线主机的 null 行为
  - heatmap 时区:写入 ts 落在不同小时,断言 `dow/hour` 命中

前端:

- `pages/InsightsPage.test.tsx` — mock 三个 API,断言渲染结构、列点击切排序、导出按钮触发抽屉
- `components/HeatmapWeekHour.test.tsx` — 给定 cells,断言 cell 数、tooltip 文本、空格降级
- `components/UtilizationTable.test.tsx` — null 排序到末尾、点击跳详情

## 部署 / 性能

- 47 台主机 × 30d × 5min/sample ≈ 405k samples,聚合按 host_id GROUP BY,Timescale 单 chunk index 走 `idx_samples_host_ts`,实测应在 200-500ms 内
- 不需要改 schema.sql,不需要 migration
- 上线动作:`scripts/remote.sh sync`(后端 + 前端 dist 全量),systemd 自动 reload;然后 remote-deploy-verify skill 跑冒烟

## 后续轮次(out-of-scope,留笔记)

- 升级 Timescale continuous aggregate(`samples_hourly_by_state` 物化视图)以支撑 90d/365d 查询
- 用户画像页(从 `top_user_agg` 反过来按 user 聚合)
- 详情页加 load 历史曲线
- `/insights` 加"对比模式":选 2-3 台主机并排看 7×24 热力
