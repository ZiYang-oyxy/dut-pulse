# Phase 2：读路径 —— 分页 + 虚拟滚动 + 最新状态投影 + 热力预聚合

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers-extended-cc:subagent-driven-development (recommended) or superpowers-extended-cc:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让首页在 500+ 台规模下读路径不再随主机数线性劣化 —— API 分页、前端虚拟滚动、最新状态走投影表免全表窗口扫描、热力按桶预聚合免每次全量扫 samples。

**Architecture:** 四处改动按依赖顺序：(1) 新增 `host_latest` 投影表，采样时 upsert，`summary`/`hosts` 列表从投影读当前态（消除 `ROW_NUMBER() OVER` 全表扫）；(2) `GET /api/hosts` 增加 `limit`/`offset`/`total` 分页；(3) 前端表格引入虚拟滚动只渲染视口行；(4) 新增 `heatmap_buckets` 物化分桶表 + 定时 rollup，热力 API 优先读物化、仅最新未 rollup 的尾段查原始 samples。

**Tech Stack:** SQLite / FastAPI / React 18 + @tanstack/react-virtual / pytest / vitest。

---

### Task 1：`host_latest` 投影表 + 采样时 upsert

**Goal:** 新增每台一行的"最新采样投影"表，`collector` 写 sample 时同步 upsert，使读路径取当前态从 O(全表窗口) 降为 O(主机数) 主键查。

**Files:**
- Modify: `backend/schema.sql`（新增 `host_latest` 表）
- Modify: `backend/db.py`（`_migrate` 加 v6；新增 `upsert_host_latest` / `get_host_latest_map`）
- Modify: `backend/collector.py`（`sample_one` 写 sample 后 upsert 投影）
- Test: `tests/test_db_host_latest.py`、`tests/test_collector_latest.py`

**Acceptance Criteria:**
- [ ] schema v6：`host_latest(host_id PK, ts, state, reachable, load_5m, nproc, load_ratio, disk_root_pct, mem_used_pct, active_users, min_idle_sec, top_user, top_user_from)`
- [ ] `_migrate` 从 v5 升 v6 不丢数据；旧库升级后 `host_latest` 为空表（首次采样回填）
- [ ] `sample_one` 每次写 sample 后投影行与该 sample 一致
- [ ] `get_host_latest_map(conn, host_ids)` 返回 `{host_id: row}`，仅主键查

**Verify:** `.venv/bin/pytest tests/test_db_host_latest.py tests/test_collector_latest.py tests/test_db_migrate_v3_to_v4.py -v` → all pass

**Steps:**

- [ ] **Step 1：写失败测试**

```python
# tests/test_db_host_latest.py
from backend.db import init_db, upsert_host_latest, get_host_latest_map, add_host
from backend.models import HostIn

def test_upsert_and_read(tmp_path):
    conn = init_db(tmp_path / "db.sqlite")
    h = add_host(conn, HostIn(hostname="h", ssh_target="root@h"))
    upsert_host_latest(conn, h.id, ts=1000, state="FREE", reachable=True,
                       load_5m=0.1, nproc=8, load_ratio=0.01, disk_root_pct=50,
                       mem_used_pct=10.0, active_users=0, min_idle_sec=None,
                       top_user=None, top_user_from=None)
    m = get_host_latest_map(conn, [h.id])
    assert m[h.id]["state"] == "FREE"
    # 第二次 upsert 覆盖
    upsert_host_latest(conn, h.id, ts=1060, state="BUSY", reachable=True,
                       load_5m=9.0, nproc=8, load_ratio=1.1, disk_root_pct=50,
                       mem_used_pct=20.0, active_users=1, min_idle_sec=10,
                       top_user="alice", top_user_from="1.2.3.4")
    m = get_host_latest_map(conn, [h.id])
    assert m[h.id]["state"] == "BUSY" and m[h.id]["ts"] == 1060
```

- [ ] **Step 2：运行测试确认失败**

Run: `.venv/bin/pytest tests/test_db_host_latest.py -v`
Expected: FAIL —— 无 `upsert_host_latest`。

- [ ] **Step 3：schema + 迁移 + DB 函数**

```sql
-- backend/schema.sql 末尾追加
CREATE TABLE IF NOT EXISTS host_latest (
  host_id       INTEGER PRIMARY KEY REFERENCES hosts(id) ON DELETE CASCADE,
  ts            INTEGER NOT NULL,
  state         TEXT NOT NULL,
  reachable     INTEGER NOT NULL,
  load_5m       REAL,
  nproc         INTEGER,
  load_ratio    REAL,
  disk_root_pct INTEGER,
  mem_used_pct  REAL,
  active_users  INTEGER,
  min_idle_sec  INTEGER,
  top_user      TEXT,
  top_user_from TEXT
);
```

```python
# backend/db.py —— CURRENT_SCHEMA_VERSION 改为 6;_migrate 末尾追加
    if version < 6:
        with conn:
            conn.executescript(
                """CREATE TABLE IF NOT EXISTS host_latest (
                  host_id INTEGER PRIMARY KEY REFERENCES hosts(id) ON DELETE CASCADE,
                  ts INTEGER NOT NULL, state TEXT NOT NULL, reachable INTEGER NOT NULL,
                  load_5m REAL, nproc INTEGER, load_ratio REAL, disk_root_pct INTEGER,
                  mem_used_pct REAL, active_users INTEGER, min_idle_sec INTEGER,
                  top_user TEXT, top_user_from TEXT
                )"""
            )
            conn.execute("PRAGMA user_version = 6")
            version = 6

def upsert_host_latest(conn, host_id, *, ts, state, reachable, load_5m, nproc,
                       load_ratio, disk_root_pct, mem_used_pct, active_users,
                       min_idle_sec, top_user, top_user_from, commit=True):
    conn.execute(
        """INSERT INTO host_latest(host_id, ts, state, reachable, load_5m, nproc,
             load_ratio, disk_root_pct, mem_used_pct, active_users, min_idle_sec,
             top_user, top_user_from)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(host_id) DO UPDATE SET
             ts=excluded.ts, state=excluded.state, reachable=excluded.reachable,
             load_5m=excluded.load_5m, nproc=excluded.nproc, load_ratio=excluded.load_ratio,
             disk_root_pct=excluded.disk_root_pct, mem_used_pct=excluded.mem_used_pct,
             active_users=excluded.active_users, min_idle_sec=excluded.min_idle_sec,
             top_user=excluded.top_user, top_user_from=excluded.top_user_from""",
        (host_id, ts, state, int(reachable), load_5m, nproc, load_ratio,
         disk_root_pct, mem_used_pct, active_users, min_idle_sec, top_user, top_user_from),
    )
    if commit:
        conn.commit()

def get_host_latest_map(conn, host_ids):
    if not host_ids:
        return {}
    ph = ",".join("?" for _ in host_ids)
    rows = conn.execute(f"SELECT * FROM host_latest WHERE host_id IN ({ph})", host_ids).fetchall()
    return {r["host_id"]: r for r in rows}
```

- [ ] **Step 4：`sample_one` 写投影**（紧接 `insert_sample` 之后，传 `commit=False` 与 Phase1 批量边界一致）

```python
# backend/collector.py —— insert_sample 之后追加
    upsert_host_latest(
        conn, host.id, ts=ts, state=decision.state, reachable=reachable,
        load_5m=parsed.load_5m, nproc=parsed.nproc, load_ratio=parsed.load_ratio,
        disk_root_pct=parsed.disk_root_pct, mem_used_pct=parsed.mem_used_pct,
        active_users=parsed.active_users, min_idle_sec=parsed.min_idle_sec,
        top_user=parsed.top_user, top_user_from=parsed.top_user_from, commit=commit,
    )
```
（fatal 兜底分支同样写一条 UNREACH 投影。）`tests/test_collector_latest.py`：采一台后断言 `get_host_latest_map` 与 `latest_sample` 一致。

- [ ] **Step 5：运行测试确认通过**

Run: `.venv/bin/pytest tests/test_db_host_latest.py tests/test_collector_latest.py -v`
Expected: PASS

- [ ] **Step 6：提交**

```bash
git add backend/schema.sql backend/db.py backend/collector.py tests/test_db_host_latest.py tests/test_collector_latest.py
git commit -m "feat(db): add host_latest projection table; collector upserts on each sample"
```

---

### Task 2：`summary` 与列表当前态走投影表

**Goal:** `GET /api/summary` 的状态计数、`GET /api/hosts` 的 latest-sample 子查询改读 `host_latest`，消除两处 `ROW_NUMBER() OVER (... samples ...)` 全表扫。

**Files:**
- Modify: `backend/api/summary.py:27-38`
- Modify: `backend/api/hosts.py:111-120`
- Test: `tests/test_api_summary.py`、`tests/test_api_hosts_list.py`（断言结果不变）

**Acceptance Criteria:**
- [ ] `summary` 计数与改动前对同一数据集结果一致
- [ ] `hosts` 列表的 `current` 字段与改动前一致
- [ ] 两处 SQL 不再出现 `FROM samples` 的窗口函数（grep 验证）

**Verify:** `.venv/bin/pytest tests/test_api_summary.py tests/test_api_hosts_list.py -v` → all pass

**Steps:**

- [ ] **Step 1：调整测试 fixture** —— 现有测试通过 collector 落库即自动有投影（Task 1 已接），无需新 seed。先运行确认现状绿，再改实现。

- [ ] **Step 2：改 `summary.py`**

```python
# backend/api/summary.py —— 替换 latest CTE
    rows = conn.execute(
        """SELECT hl.host_id, hl.state, hl.ts
           FROM host_latest hl JOIN hosts h ON h.id = hl.host_id
           WHERE h.enabled = 1"""
    ).fetchall()
```

- [ ] **Step 3：改 `hosts.py`** —— 用 `get_host_latest_map` 替换 `latest_samples_sql`

```python
# backend/api/hosts.py
    from backend.db import get_host_latest_map
    sample_by_host = get_host_latest_map(conn, host_ids)
```
（投影行字段名与原 samples 行兼容：`state`/`load_5m`/`nproc`/`load_ratio`/`active_users`/`min_idle_sec`/`top_user`/`top_user_from`/`disk_root_pct`/`mem_used_pct` 均在。`HostCurrent` 构造代码不变。）

- [ ] **Step 4：运行测试确认通过**

Run: `.venv/bin/pytest tests/test_api_summary.py tests/test_api_hosts_list.py -v`
Expected: PASS

- [ ] **Step 5：提交**

```bash
git add backend/api/summary.py backend/api/hosts.py
git commit -m "perf(api): read current state from host_latest projection (drop full-table window scans)"
```

---

### Task 3：`GET /api/hosts` 分页

**Goal:** 列表 API 支持 `limit`/`offset`，响应附 `total`，使前端可分页/无限滚动而不必一次拉全部 host。默认 `limit=200` 兼容现状。

**Files:**
- Modify: `backend/api/hosts.py`（list endpoint 加分页参数 + total）
- Modify: `backend/api/schemas.py`（`HostListResponse` 加 `total`/`limit`/`offset`）
- Test: `tests/test_api_hosts_pagination.py`

**Acceptance Criteria:**
- [ ] `?limit=10&offset=0` 返回前 10 条，`total` = 过滤后总数（非本页数）
- [ ] `offset` 超过 total 返回空 `hosts` 且 `total` 正确
- [ ] 分页发生在 state 过滤之后、heatmap 计算之前（只对本页 host 算重聚合）
- [ ] 不传分页参数时默认 `limit=200, offset=0`，与现状兼容

**Verify:** `.venv/bin/pytest tests/test_api_hosts_pagination.py tests/test_api_hosts_list.py -v` → all pass

**Steps:**

- [ ] **Step 1：写失败测试**

```python
# tests/test_api_hosts_pagination.py —— 借用 conftest 的 client fixture(注入 50 台)
def test_limit_offset_and_total(client_with_50_hosts):
    r = client_with_50_hosts.get("/api/hosts?limit=10&offset=0")
    body = r.json()
    assert len(body["hosts"]) == 10
    assert body["total"] == 50
    r2 = client_with_50_hosts.get("/api/hosts?limit=10&offset=45")
    assert len(r2.json()["hosts"]) == 5
```
（若无 50-host fixture，在 `tests/conftest.py` 加一个 `client_with_50_hosts`，复用 `_seed.py` 批量插入。）

- [ ] **Step 2：运行测试确认失败**

Run: `.venv/bin/pytest tests/test_api_hosts_pagination.py -v`
Expected: FAIL —— 响应无 `total`，无分页。

- [ ] **Step 3：实现分页** —— 在 `hosts.py` list endpoint：state 过滤得到 `kept_ids` 后，`total = len(kept_ids)`，按 `offset:offset+limit` 切片得 `page_ids`，后续 heatmap/vacancy/login/reboot 只对 `page_ids` 计算。

```python
# backend/api/hosts.py 关键片段
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    ...
    total = len(kept_ids)
    page_ids = kept_ids[offset : offset + limit]
    kept_set = set(page_ids)        # 下游聚合/构造只对本页
    ... compute_heatmap(conn, page_ids, ...) ...
    return HostListResponse(hosts=items, total=total, limit=limit, offset=offset)
```

```python
# backend/api/schemas.py —— HostListResponse
class HostListResponse(BaseModel):
    hosts: list[HostListItem]
    total: int = 0
    limit: int = 200
    offset: int = 0
```

- [ ] **Step 4：运行测试确认通过**

Run: `.venv/bin/pytest tests/test_api_hosts_pagination.py tests/test_api_hosts_list.py -v`
Expected: PASS

- [ ] **Step 5：提交**

```bash
git add backend/api/hosts.py backend/api/schemas.py tests/test_api_hosts_pagination.py tests/conftest.py
git commit -m "feat(api): paginate GET /api/hosts with limit/offset/total"
```

---

### Task 4：前端类型 + api 客户端支持分页

**Goal:** 前端 `listHosts` 透传 `limit`/`offset`，类型加 `total`，为虚拟滚动/分页做准备。

**Files:**
- Modify: `frontend/src/types.ts`（`HostListResponse` 加 `total`；`ListHostsParams` 加 `limit`/`offset`）
- Modify: `frontend/src/lib/api.ts:39-57`
- Test: `frontend/src/lib/api.test.ts`

**Acceptance Criteria:**
- [ ] `listHosts({limit:50, offset:100})` 生成 `?limit=50&offset=100`
- [ ] 类型 `HostListResponse.total: number`
- [ ] 现有 api 测试不破

**Verify:** `( cd frontend && npm test -- --run src/lib/api.test.ts )` → pass

**Steps:**

- [ ] **Step 1：写失败测试** —— 在 `api.test.ts` 加断言 query string 含 `limit`/`offset`。

- [ ] **Step 2：运行确认失败**

Run: `( cd frontend && npm test -- --run src/lib/api.test.ts )`
Expected: FAIL

- [ ] **Step 3：实现**

```typescript
// frontend/src/lib/api.ts —— listHosts 内追加
  if (p.limit != null) q.set("limit", String(p.limit));
  if (p.offset != null) q.set("offset", String(p.offset));
```

```typescript
// frontend/src/types.ts
export interface ListHostsParams {
  /* ...原有... */ limit?: number; offset?: number;
}
export interface HostListResponse { hosts: HostListItem[]; total: number; limit?: number; offset?: number; }
```

- [ ] **Step 4：运行确认通过**

Run: `( cd frontend && npm test -- --run src/lib/api.test.ts )`
Expected: PASS

- [ ] **Step 5：提交**

```bash
git add frontend/src/types.ts frontend/src/lib/api.ts frontend/src/lib/api.test.ts
git commit -m "feat(fe): listHosts supports limit/offset; HostListResponse has total"
```

---

### Task 5：前端表格虚拟滚动

**Goal:** `HostTable` 用 `@tanstack/react-virtual` 只渲染视口内行，500 行不再一次性挂载上千 SVG 热力节点；保留排序、normal/abnormal 分组、表头不变。

**Files:**
- Modify: `frontend/package.json`（加 `@tanstack/react-virtual`）
- Modify: `frontend/src/components/HostTable.tsx`
- Test: `frontend/src/components/HostTable.test.tsx`（断言大列表只渲染部分行）

**Acceptance Criteria:**
- [ ] 给 300 台数据，DOM 中 `host-row-*` 数量 < 全量（仅视口 + overscan）
- [ ] 排序点击仍生效（现有 HostTable 测试不破）
- [ ] normal / abnormal 分组顺序保留（abnormal 段在末尾）
- [ ] 滚动到底能渲染最后一行（用 scrollTo + 断言末行出现）

**Verify:** `( cd frontend && npm test -- --run src/components/HostTable.test.tsx )` → pass

**Steps:**

- [ ] **Step 1：装依赖**

```bash
cd frontend && npm install @tanstack/react-virtual@^3
```

- [ ] **Step 2：写失败测试** —— 渲染 300 行，断言初始 `getAllByTestId(/host-row-/)` 数量远小于 300（如 < 60）。

- [ ] **Step 3：运行确认失败**（当前全量渲染 → 300 行全在 DOM）

Run: `( cd frontend && npm test -- --run src/components/HostTable.test.tsx )`
Expected: FAIL

- [ ] **Step 4：改 `HostTable`** —— 把 `<tbody>` 内的 `.map()` 换成虚拟化。表格虚拟滚动用固定行高 + 容器 `maxHeight` + `useVirtualizer`。合并 normal/abnormal 为单一有序数组（abnormal 段前插一条分隔"行"作为 sticky header 或普通分隔 row），对该数组虚拟化。

```tsx
// frontend/src/components/HostTable.tsx 关键结构
import { useVirtualizer } from "@tanstack/react-virtual";
const parentRef = useRef<HTMLDivElement>(null);
const items = useMemo(() => {
  const out: ({ kind: "row"; host: HostListItem } | { kind: "sep"; count: number })[] = [];
  for (const h of normal) out.push({ kind: "row", host: h });
  if (abnormal.length) out.push({ kind: "sep", count: abnormal.length });
  for (const h of abnormal) out.push({ kind: "row", host: h });
  return out;
}, [normal, abnormal]);
const rowVirtualizer = useVirtualizer({
  count: items.length,
  getScrollElement: () => parentRef.current,
  estimateSize: () => 44,
  overscan: 12,
});
// 渲染:外层 <div ref={parentRef} style={{maxHeight: '72vh', overflow:'auto'}}>,
// 表头单独 sticky;表体用 position:absolute + translateY(virtualItem.start) 定位每行。
```
注意：HTML `<table>` 内做虚拟化需改为基于 div/grid 的表格布局，或用 padding-top/bottom 占位法保留 `<table>`。推荐 padding 占位法（改动最小，保留语义）：在 `<tbody>` 内首尾插占位 `<tr>`，中间只渲染 `virtualItems`。

- [ ] **Step 5：运行确认通过**

Run: `( cd frontend && npm test -- --run )`
Expected: PASS（全前端套件）

- [ ] **Step 6：提交**

```bash
git add frontend/package.json frontend/package-lock.json frontend/src/components/HostTable.tsx frontend/src/components/HostTable.test.tsx
git commit -m "perf(fe): virtualize HostTable rows for 500+ host scale"
```

---

### Task 6：热力物化表 `heatmap_buckets` + rollup

**Goal:** 新增按 `(host_id, window_kind, bucket_start)` 物化的主导状态分桶表，由 scheduler 定时 rollup 已完整桶；热力 API 优先读物化，仅查询最新未 rollup 的尾段原始 samples，避免每次列表请求全量重扫 samples。

**Files:**
- Modify: `backend/schema.sql` / `backend/db.py`（schema v7 + `heatmap_buckets` 表 + `rollup_heatmap` 函数）
- Modify: `backend/scheduler.py`（新增定时 rollup job）
- Modify: `backend/api/heatmap.py`（`compute_heatmap` 物化优先 + 尾段补算）
- Test: `tests/test_heatmap_rollup.py`、`tests/test_api_heatmap.py`（结果一致性）

**Acceptance Criteria:**
- [ ] `heatmap_buckets(host_id, window_kind, bucket_start, state)` 唯一键 `(host_id, window_kind, bucket_start)`
- [ ] `rollup_heatmap` 对"已完整"（结束时间 < now）的桶写入主导状态，幂等（重复 rollup 不产生重复行）
- [ ] `compute_heatmap` 物化优先 + 尾段原始补算的结果，与现行全量算法对同一数据集逐桶一致（回归断言）
- [ ] scheduler 注册 rollup job（如每 10 分钟）

**Verify:** `.venv/bin/pytest tests/test_heatmap_rollup.py tests/test_api_heatmap.py -v` → all pass

**Steps:**

- [ ] **Step 1：写一致性失败测试** —— 造一段 samples，分别用"纯原始全量算"与"rollup 后物化优先算"得到的热力数组，断言逐桶相等。

```python
# tests/test_heatmap_rollup.py 思路
def test_materialized_matches_raw(tmp_path):
    conn = init_db(tmp_path / "db.sqlite")
    # seed: 一台 host 24h 内若干 samples,跨多个 1h 桶
    raw = compute_heatmap_raw(conn, [hid], "24h", now)      # 旧实现(临时保留为 _raw)
    rollup_heatmap(conn, window="24h", now=now)
    mat = compute_heatmap(conn, [hid], "24h", now)          # 新:物化优先
    assert mat[hid] == raw[hid]
```

- [ ] **Step 2：运行确认失败**

Run: `.venv/bin/pytest tests/test_heatmap_rollup.py -v`
Expected: FAIL —— 无 `rollup_heatmap`、无物化表。

- [ ] **Step 3：schema + rollup + 物化优先查询**

```sql
-- backend/schema.sql
CREATE TABLE IF NOT EXISTS heatmap_buckets (
  host_id      INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
  window_kind  TEXT NOT NULL,         -- '24h' | '7d' | '30d'
  bucket_start INTEGER NOT NULL,      -- 桶起始 epoch
  state        TEXT NOT NULL,
  PRIMARY KEY (host_id, window_kind, bucket_start)
);
```

`rollup_heatmap(conn, window, now)`：对每个 host、每个"已完整"桶（`bucket_start + bucket_sec <= now`）跑现有 dominant SQL（`heatmap.py` 的 `_PRIO_CASE` 逻辑），`INSERT ... ON CONFLICT DO NOTHING` 写入物化表（已完整桶状态不再变，故幂等且无需更新）。

`compute_heatmap` 改为：读物化表覆盖的桶 + 对最新未完整尾段（通常 1 个桶）查原始 samples 补算，再拼成数组。把旧全量实现保留为 `compute_heatmap_raw` 供测试对比。

- [ ] **Step 4：scheduler 注册 rollup job**

```python
# backend/scheduler.py —— start() 内 add_job
        self._aps.add_job(self._rollup_job, "interval", minutes=10,
                          coalesce=True, max_instances=1, id="rollup")
# _rollup_job: for w in ("24h","7d","30d"): rollup_heatmap(self._conn, window=w, now=int(self._time()))
```

- [ ] **Step 5：运行确认通过**

Run: `.venv/bin/pytest tests/test_heatmap_rollup.py tests/test_api_heatmap.py -v`
Expected: PASS

- [ ] **Step 6：提交**

```bash
git add backend/schema.sql backend/db.py backend/scheduler.py backend/api/heatmap.py tests/test_heatmap_rollup.py
git commit -m "perf(heatmap): materialize completed buckets; query raw only for trailing bucket"
```

---

## 验收口径（Phase 2 完成判据）

- [ ] 全量后端 + 前端测试通过：`.venv/bin/pytest && ( cd frontend && npm test -- --run )`
- [ ] `summary`/列表当前态查询不再扫全 samples（grep 无 `ROW_NUMBER` over samples）
- [ ] `/api/hosts` 支持 `limit/offset/total`
- [ ] 前端 300+ 行只渲染视口行（Task 5 测试断言）
- [ ] 热力物化结果与原始算法逐桶一致（Task 6 测试断言）
- [ ] 冒烟通过：`bash scripts/smoke_full.sh`
