# 详情页 state-timeline 重设计 — 加入登录 / 重启频次维度

## 背景

`/hosts/:id` 详情页当前的 `StateTimeline` 只画两层:状态色带 + 会话竖线 marker(LOAD 折线已注释关闭)。运维拿到一台机器的详情时,没法快速回答两个常见问题:

- 这台机器**最近被人登录的密度**怎么样(谁、什么时间段)?
- **重启频次**怎么样,有没有不正常的重启(系统抖动、误操作)?

首页 `HostRow` 已经有 `login_heatmap` / `reboot_heatmap` 三层堆叠(登录 / 状态 / 重启)给了一个粗略概览,详情页应该是同一组信息的"放大版":同样三层布局,但桶更细、tooltip 更详尽,并且色系与首页同源。

## 目标

让详情页时间线一屏给出三个维度,在同一时间轴上对齐:

1. **登录频次热度条**(顶部) — 桶级聚合,色深表频次。hover 显示该桶所有 session 明细(用户 / 登录时间,上限 5,超出 +N more)。
2. **重启频次热度条**(中部) — 同结构,色深表频次。hover 显示该桶第一次重启的精确分钟与次数。
3. **状态色带**(底部) — 沿用现有"段合并"算法,与之前几乎不变。

加 NOW 红线虚线贯穿三轨,以及窗口自适应的中文时间轴。

## 非目标

- 不动首页 `HostRow` 的 FreqBar / Heatbar。
- 不抽公共组件给首页和详情页共用——两边 props 形态差异较大,共享反而复杂。共享色彩函数 `loginHeatColor` / `rebootHeatColor` 已在 `lib/states.ts`,直接用。
- 不改 `state_changes` / `sessions` / `boots` 表结构。
- 不恢复 LOAD 折线(P1-4 已停)。

## 决策摘要

| 维度 | 决策 | 理由 |
|---|---|---|
| 布局 | C 方案:登录 + 重启 + 状态 三轨堆叠 | 与首页同结构,直观分轨,不会因密度糊掉 |
| 桶粒度 | 24h=24/7d=168/30d=30 | 详情页钻取场景需要更细粒度,30d 用 1d 桶更接近"日历感" |
| tooltip 内容 | 登录:5 条明细 + 溢出计数;重启:首次重启精确分钟 + 次数 | hover 一次给出 actionable 信息,无需点击下钻 |
| 空桶 | 极淡底色(沿用首页 `bg-border/30`) | 让热度条作为"连续带子",空桶不让条带"碎掉" |
| NOW 线 | `--state-busy` 红虚线贯穿三轨,顶部带 "NOW" 角标 | 详情页常被用来回答"现在这一刻在哪" |
| 色系 | 登录=`loginHeatColor()`(busy 红)/ 重启=`rebootHeatColor()`(蓝)/ 状态=`--state-*` 变量 | 与首页 100% 同源,未来改色一处即可 |
| hover 数据 | 后端一次返回 `buckets.login_detail`,前端零延迟 | 7d×168 桶×5 条 ≈ 几十 KB JSON,可接受 |

## 架构

```
backend/app.py  /api/hosts/{id}
   │
   ├─ 复用 window_start = now - count*bucket_sec  (与现有逻辑相同)
   ├─ SQL #1: bucket 频次 (login + reboot,各一次 fetch)
   ├─ SQL #2: bucket 内 sessions 明细(window function 取每桶最近 5 条 + 溢出计数)
   └─ 返回 buckets:{ count, bucket_sec, start_ts, login[], reboot[], login_detail[][], login_overflow[] }
                                                                         │
                                                                         ▼
frontend/src/types.ts   HostDetailResp 增 buckets?: TimelineBuckets
frontend/src/components/StateTimeline.tsx
   │
   ├─ <LoginHeatRow buckets login_detail overflow start_ts bucket_sec>  ← 新
   ├─ <RebootHeatRow buckets start_ts bucket_sec>                        ← 新
   ├─ <StateBandRow segments>                                            ← 抽自现有
   ├─ <NowLine>                                                           ← 新
   └─ <AxisRow window start_ts bucket_sec>                                ← 新
```

每个子组件独立处理 hover,不共享 SVG viewBox。tooltip 用项目已有的 `useClampedAnchor` hook(避免窄屏溢出)。

## API 契约

### `GET /api/hosts/{id}?window={24h|7d|30d}`

响应扩展(其余字段不变):

```jsonc
{
  "host": {...},
  "kpi": {...},
  "reasons": [...],
  "timeline": [...],   // 不变
  "sessions": [...],   // 不变,详情表用,与新增的 login_detail 是不同视图
  "buckets": {
    "count": 168,
    "bucket_sec": 3600,
    "start_ts": 1717000000,
    "login":  [0,0,1,3,...],          // length=count
    "reboot": [0,0,0,1,0,...],        // length=count
    "login_detail": [                  // length=count
      [],
      [{"user":"alice","login_ts":1717003500,"from_ip":"192.0.2.8"}],
      ...
    ],
    "login_overflow": [0,0,2,0,...]   // 超出 5 条的数量
  }
}
```

### 桶规格

| window | count | bucket_sec | 与首页一致性 |
|--------|-------|------------|--------------|
| 24h | 24 | 3600 (1h) | ✅ 一致 |
| 7d  | 168 | 3600 (1h) | ⚠️ 详情页更细(首页 7d 是 7h/桶) |
| 30d | 30  | 86400 (1d) | ⚠️ 详情页更细(首页 30d 是 30h/桶) |

详情页不与首页对齐桶数,这是有意识的"钻取放大"。`buckets.bucket_sec` 在响应里已显式给出,前端不假设。

## 后端实现

`backend/app.py` 详情路由 (~line 391-557) 内追加:

1. **构造 `buckets` 字典**:在已有 `now` / `window_start` / `buckets`(变量名冲突)的位置上方,把现存 `buckets` 局部变量改名为 `bucket_count` 避免与新字段冲突。
2. **登录 / 重启频次**:复制 `/api/hosts` 路由 line 281-306 的 SQL,改成 `host_id = $1`(单机版本)。
3. **登录明细 + 溢出**:新 SQL,使用 window function:
   ```sql
   WITH ranked AS (
     SELECT "user", login_ts, from_ip,
            (($1 - login_ts)/$2)::int AS bucket_idx,
            ROW_NUMBER() OVER (PARTITION BY (($1 - login_ts)/$2)::int ORDER BY login_ts DESC) AS rn
     FROM sessions
     WHERE host_id=$3 AND login_ts >= $4 AND login_ts < $5
   )
   SELECT bucket_idx, rn, "user", login_ts, from_ip
   FROM ranked
   ORDER BY bucket_idx, rn
   ```
   Python 侧把 `rn<=5` 的塞到 `login_detail[idx]`,`rn>5` 计入 `login_overflow[idx]`。注意 `bucket_idx` 是"距 now 的桶距",前端展示时是 `count - 1 - idx`(or 反转;见下)。
4. **桶索引方向**:统一用"`0` = 最远(start_ts),`count-1` = 最近(now 一侧)"。`bucket_idx` 公式:`((login_ts - start_ts) / bucket_sec)::int`。这样前端可以直接 `arr[i]` 对应 `start_ts + i * bucket_sec` 这个桶的左边界。**改用此公式,不沿用首页的"距 now 倒数"约定**——详情页字段独立,不需要兼容首页约定。

`/api/hosts` 路由本身不动。

## 前端实现

### `frontend/src/types.ts`

```ts
export interface TimelineBucketDetail {
  user: string;
  login_ts: number;
  from_ip: string | null;
}

export interface TimelineBuckets {
  count: number;
  bucket_sec: number;
  start_ts: number;
  login: number[];
  reboot: number[];
  login_detail: TimelineBucketDetail[][];
  login_overflow: number[];
}

// HostDetailResp 增字段
export interface HostDetailResp {
  // ...
  buckets?: TimelineBuckets;
}
```

### `frontend/src/components/StateTimeline.tsx`

```tsx
<div className="tl-frame">
  <WindowControl ... />     {/* 复用现有 */}
  <div className="tl-grid">
    <LoginHeatRow b={buckets} />    {/* 新 */}
    <RebootHeatRow b={buckets} />   {/* 新 */}
    <StateBandRow segments={segments} />  {/* 现有 SVG 段抽出 */}
  </div>
  <AxisRow win={win} buckets={buckets} />  {/* 新 */}
  <NowLine />               {/* 新,绝对定位贯穿三轨 */}
  <Legend ... />            {/* 新 */}
</div>
```

**hover 实现**:每行 `LoginHeatRow` / `RebootHeatRow` 用事件委托(单 `onMouseMove` + `closest('[data-idx]')`),与 `FreqBar` 一致。tooltip 用 `useClampedAnchor` hook + portal,与 `HostRow` 现有方案一致。

**轴标签**(`AxisRow`):
- 24h:每 6 桶一个标签 → `00:00 / 06:00 / 12:00 / 18:00 / 今天`
- 7d:每 24 桶一个标签 → 用 `start_ts + i*24*3600` 算出星期几(`周一 / 周二 / ...`)
- 30d:每 7 桶一个标签 → 月日格式(`5月29日 / 6月5日 / ...`)

`start_ts` 来自后端,避免客户端时区问题。

### 颜色

- **登录 cell**:`loginHeatColor(count, max)` — 已存在于 `lib/states.ts`。`max = Math.max(1, ...buckets.login)`。
- **重启 cell**:`rebootHeatColor(count, max)` — 同上。
- **状态段**:沿用 `STATE_COLOR` 映射(`var(--state-busy)` 等),不变。
- **空桶**:`bg-border/30` 透出底色,与首页 FreqBar 一致。
- **NOW 线**:`var(--state-busy)` 红虚线 1px,顶部 "NOW" 标签。

## 错误 / 边界处理

- **`buckets` 缺失或空数组**:子组件返回 `null`,只画状态色带(优雅降级,兼容老缓存数据)。
- **某桶 `login_detail.length < login[i]`**:tooltip 仍显示已有明细 + "+N more" 用 `login_overflow[i]`(避免明细查询和频次查询不同步时显示矛盾)。
- **新机器无 sessions/boots**:数组全 0,热度条整行呈空桶底色。
- **桶索引方向反了**:写双向单元测试覆盖(`buckets.start_ts + idx*bucket_sec` 必须落入对应明细的 `login_ts` 范围)。
- **段合并后 timeline 为空** + buckets 也为空:仍显示 "暂无时间线数据"(现有逻辑保留)。

## 测试

### 后端 (`tests/`)

- **`tests/test_app_host_detail.py`** 新增:
  - `test_buckets_shape_24h_7d_30d`:三个窗口下 buckets.count / bucket_sec 正确。
  - `test_buckets_login_overflow`:某桶塞 7 条 session,验证 `login_detail[i].length===5` 且 `login_overflow[i]===2`。
  - `test_buckets_index_alignment`:某桶 `i` 的 detail 中 `login_ts` 落在 `[start_ts+i*bs, start_ts+(i+1)*bs)`。
  - `test_buckets_empty_host`:无 sessions/boots,login/reboot 全 0、明细全空。
  - `test_buckets_excludes_out_of_window`:窗口外的 session 不出现。

### 前端 (`frontend/src/components/StateTimeline.test.tsx`)

- **`renders three rows when buckets present`**:登录行 / 重启行 / 状态行各自 `data-testid` 可见。
- **`renders only state band when buckets undefined`**:向后兼容。
- **`login hover shows up to 5 details + overflow`**:模拟 hover 桶 i,断言 tooltip 文本包含 5 条 + "+N more"。
- **`reboot hover shows minute precision`**:断言 tooltip 包含 `formatTs(start_ts + i*bs)` 类格式。
- **`now line positioned at right edge`**:DOM 检查 NOW line 的 `right: 0`。
- **`axis labels adapt by window`**:24h / 7d / 30d 三种窗口下 axis labels 数量与文案符合预期。

### 视觉烟囱

- 手动浏览器开 `/hosts/:id?window=7d`,确认三轨颜色与首页同源、tooltip 不溢出窄屏、NOW 线对齐右边界。

## 实现顺序

1. 后端 SQL + buckets 响应字段(可独立 ship,前端老组件忽略新字段)。
2. 前端 types 扩展。
3. 抽出 `StateBandRow`(纯重构,先保证现有 SVG 行为不变)。
4. 实现 `LoginHeatRow` + tooltip。
5. 实现 `RebootHeatRow` + tooltip。
6. 实现 `AxisRow`(中文时间轴) + `NowLine` + `Legend`。
7. 把 5 个子组件组装到 `StateTimeline`,删除旧 SVG 单层布局。
8. 更新单测 + 视觉烟囱。
9. 提交。

## 风险与回退

- **风险**:7d 窗口下 168 桶 × 5 条明细 ≈ 840 个 JSON 对象,如果某机器一周登录 1000+ 次,JSON 仍可能超 100KB。**缓解**:每桶 5 条上限是硬约束,1000 次登录最坏 168×5=840 对象,稳定上界。
- **风险**:`useClampedAnchor` 当前供 popover/tooltip 用,频繁 hover 可能引起重复定位。**缓解**:与首页 FreqBar 同行为,已有验证。
- **回退**:`buckets` 字段是可选的;`buckets` 缺失时前端只画状态色带(本次重构不再保留旧的 sessions 竖线 marker——session 信息全部由登录热度行 + tooltip 表达,语义不重复)。回退只需让后端临时不返回 `buckets`。
- **关于旧 sessions marker**:本设计**移除** `StateTimeline.tsx` 现有的"会话竖线"代码;最近 session 的钻取由下方 `SessionTable` 提供(已存在),登录密度由热度行表达,无信息丢失。
