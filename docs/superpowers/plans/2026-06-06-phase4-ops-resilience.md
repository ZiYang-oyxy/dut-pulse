# Phase 4：运维与韧性 —— 可观测性 + 批量导入 + 推送刷新 + 标签关联表

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers-extended-cc:subagent-driven-development (recommended) or superpowers-extended-cc:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 500+ 台规模下让中控机可观测、可批量运维、读压力可控 —— 暴露 Prometheus 指标（采集耗时/失败率/队列深度/tick 时延）、host 批量导入、前端从轮询改增量推送、标签查询从 LIKE 改关联表。

**Architecture:** 四条相互独立的运维改进：(1) `prometheus_client` 暴露 `/metrics`，scheduler/collector 在关键路径打点；(2) CLI/API 支持 YAML/CSV 批量导入 host；(3) 前端用 SSE（`/api/stream`）推送 summary + 变更，替代每 30s 全量 `listHosts` 轮询；(4) 新增 `host_tags` 关联表 + 迁移，标签过滤/facets 走索引 join 取代 `tags LIKE '%"x"%'`。

**Tech Stack:** prometheus_client / FastAPI SSE（`StreamingResponse` / `sse-starlette`）/ React + EventSource / PyYAML / SQLite 或 PG（依 Phase 3 当前后端）。

**前置依赖：** Phase 1–3 已落地（指标点位依赖 worker 池/批量提交；推送依赖 `host_latest` 投影；tag 表迁移建议在 Phase 3 后端选定后做）。

---

### Task 1：Prometheus 指标端点 + 采集路径打点

**Goal:** 暴露 `/metrics`，对外提供 tick 时延、单台采集耗时、采集失败计数、队列深度、worker 在采数、各状态主机数等指标。

**Files:**
- Modify: `pyproject.toml`（加 `prometheus-client>=0.20`）
- Create: `backend/metrics.py`（指标定义）
- Modify: `backend/app.py`（挂 `/metrics`）
- Modify: `backend/scheduler.py` / `backend/collector.py`（打点）
- Test: `tests/test_metrics.py`

**Acceptance Criteria:**
- [ ] `GET /metrics` 返回 Prometheus 文本格式，含 `dut_tick_duration_seconds`、`dut_sample_duration_seconds`（Histogram）、`dut_sample_failures_total`（Counter，按 reason label）、`dut_queue_depth`（Gauge）、`dut_hosts_by_state`（Gauge，按 state label）
- [ ] 一次 tick 后 `dut_tick_duration_seconds` 有观测值
- [ ] 一次失联采样后 `dut_sample_failures_total{reason="unreach"}` 自增
- [ ] `/metrics` 不进 SPA catch-all（在 catch-all 之前注册）

**Verify:** `.venv/bin/pytest tests/test_metrics.py -v` → all pass

**Steps:**

- [ ] **Step 1：写失败测试**

```python
# tests/test_metrics.py
def test_metrics_endpoint(client):           # conftest client(FakeSsh)
    r = client.get("/metrics")
    assert r.status_code == 200
    assert "dut_tick_duration_seconds" in r.text

async def test_sample_failure_counted():
    from backend.metrics import SAMPLE_FAILURES
    before = SAMPLE_FAILURES.labels(reason="unreach")._value.get()
    # 触发一次失联采样(FakeSshExecutor 抛 ConnectionError)
    ...
    after = SAMPLE_FAILURES.labels(reason="unreach")._value.get()
    assert after == before + 1
```

- [ ] **Step 2：运行确认失败**

Run: `.venv/bin/pytest tests/test_metrics.py -v`
Expected: FAIL —— 无 `backend.metrics`、无 `/metrics`。

- [ ] **Step 3：定义指标 + 挂端点 + 打点**

```python
# backend/metrics.py
from prometheus_client import Counter, Gauge, Histogram
TICK_DURATION = Histogram("dut_tick_duration_seconds", "tick wall time")
SAMPLE_DURATION = Histogram("dut_sample_duration_seconds", "per-host sample wall time")
SAMPLE_FAILURES = Counter("dut_sample_failures_total", "failed samples", ["reason"])
QUEUE_DEPTH = Gauge("dut_queue_depth", "pending hosts in collect queue")
HOSTS_BY_STATE = Gauge("dut_hosts_by_state", "host count per state", ["state"])
```

```python
# backend/app.py —— 在 SPA catch-all 之前
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from fastapi import Response
@app.get("/metrics", include_in_schema=False)
def _metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
```
collector：`sample_one` 用 `with SAMPLE_DURATION.time():`，失联/超时/parse 崩溃分别 `SAMPLE_FAILURES.labels(reason=...).inc()`。scheduler：`_tick_job` 用 `TICK_DURATION.time()`，入队后 `QUEUE_DEPTH.set(normal_q.qsize()+priority_q.qsize())`；rollup 或 tick 末尾刷新 `HOSTS_BY_STATE`（从 `host_latest` 聚合）。`_spa_fallback` 的排除前缀加上 `"metrics"`。

- [ ] **Step 4：运行确认通过**

Run: `.venv/bin/pytest tests/test_metrics.py -v`
Expected: PASS

- [ ] **Step 5：提交**

```bash
git add backend/metrics.py backend/app.py backend/scheduler.py backend/collector.py pyproject.toml tests/test_metrics.py
git commit -m "feat(obs): expose /metrics with tick/sample/queue/state Prometheus metrics"
```

---

### Task 2：Host 批量导入（CLI + API）

**Goal:** 支持从 YAML/CSV 批量导入 host，单次幂等 upsert（按 `ssh_target` 唯一键），500 台不必逐条 `add-host`。

**Files:**
- Modify: `pyproject.toml`（加 `pyyaml>=6`）
- Create: `backend/bulk_import.py`（解析 + upsert 纯逻辑）
- Modify: `backend/cli.py`（`import-hosts <file>` 子命令）
- Create: `backend/api/import_hosts.py`（`POST /api/hosts/import`，可选）
- Test: `tests/test_bulk_import.py`、`tests/test_cli.py`

**Acceptance Criteria:**
- [ ] YAML/CSV 各含 `ssh_target,hostname,category,group,tags,jump_target,enabled` 列被正确解析
- [ ] 已存在 `ssh_target` 的 host 走 update（不重复插入），新 host 走 insert
- [ ] 返回 `{created, updated, errors:[{line, reason}]}`，单行错误不中断整批
- [ ] CLI `import-hosts hosts.yaml` 打印汇总

**Verify:** `.venv/bin/pytest tests/test_bulk_import.py tests/test_cli.py -v` → all pass

**Steps:**

- [ ] **Step 1：写失败测试**

```python
# tests/test_bulk_import.py
from backend.bulk_import import import_hosts_from_rows
from backend.db import init_db, get_host_by_target

def test_insert_then_update_idempotent(tmp_path):
    conn = init_db(tmp_path / "db.sqlite")
    rows = [{"ssh_target": "root@h1", "hostname": "h1", "category": "lab", "tags": "a;b"}]
    r1 = import_hosts_from_rows(conn, rows)
    assert r1["created"] == 1 and r1["updated"] == 0
    rows[0]["category"] = "prod"
    r2 = import_hosts_from_rows(conn, rows)
    assert r2["updated"] == 1 and r2["created"] == 0
    assert get_host_by_target(conn, "root@h1").category == "prod"

def test_bad_row_reported_not_fatal(tmp_path):
    conn = init_db(tmp_path / "db.sqlite")
    rows = [{"hostname": "no_target"}, {"ssh_target": "root@h2", "hostname": "h2"}]
    r = import_hosts_from_rows(conn, rows)
    assert r["created"] == 1 and len(r["errors"]) == 1
```

- [ ] **Step 2：运行确认失败**

Run: `.venv/bin/pytest tests/test_bulk_import.py -v`
Expected: FAIL —— 无 `backend.bulk_import`。

- [ ] **Step 3：实现** —— `import_hosts_from_rows(conn, rows)`：逐行校验（缺 `ssh_target` 记 error），`tags` 按 `;` 拆分，`get_host_by_target` 命中则 `update_host` 否则 `add_host`，累加计数。`cli.py` 加 `import-hosts`：按扩展名选 YAML(`yaml.safe_load`) / CSV(`csv.DictReader`)，调上面函数，打印汇总。API（可选）`POST /api/hosts/import` 接 JSON 数组同逻辑。

- [ ] **Step 4：运行确认通过**

Run: `.venv/bin/pytest tests/test_bulk_import.py tests/test_cli.py -v`
Expected: PASS

- [ ] **Step 5：提交**

```bash
git add backend/bulk_import.py backend/cli.py backend/api/import_hosts.py pyproject.toml tests/test_bulk_import.py
git commit -m "feat(cli): bulk import hosts from YAML/CSV (idempotent upsert by ssh_target)"
```

---

### Task 3：SSE 推送 summary，替代前端全量轮询

**Goal:** 新增 `GET /api/stream`（SSE），周期推送 summary 计数与"有变更的 host id"，前端订阅后只在变更时重取，降低 500 台 × 多人开页的全量轮询读压。

**Files:**
- Modify: `pyproject.toml`（加 `sse-starlette>=2`）
- Create: `backend/api/stream.py`（SSE endpoint）
- Modify: `backend/app.py`（挂 stream router，catch-all 之前）
- Modify: `frontend/src/lib/stream.ts`（EventSource 封装）+ `frontend/src/pages/DashboardPage.tsx`（订阅 + 失败回退轮询）
- Test: `tests/test_api_stream.py`、`frontend/src/lib/stream.test.ts`

**Acceptance Criteria:**
- [ ] `GET /api/stream` 返回 `text/event-stream`，首帧立即推 summary 快照
- [ ] state 变更（`host_latest` 有更新）后下一帧推送变更摘要
- [ ] 前端订阅 stream；EventSource 出错时自动回退到 30s 轮询（不退化体验）
- [ ] stream 不进 SPA catch-all

**Verify:** `.venv/bin/pytest tests/test_api_stream.py -v && ( cd frontend && npm test -- --run src/lib/stream.test.ts )` → pass

**Steps:**

- [ ] **Step 1：写失败测试** —— 后端断言响应 content-type 与首帧含 `event: summary`；前端断言 EventSource 收到消息触发回调、`onerror` 切换回退标志。

- [ ] **Step 2：运行确认失败**

Run: `.venv/bin/pytest tests/test_api_stream.py -v`
Expected: FAIL —— 无 stream endpoint。

- [ ] **Step 3：实现 SSE** —— `backend/api/stream.py`：`EventSourceResponse`，循环 `await asyncio.sleep(interval)`，每轮读 `host_latest` 算 summary，与上轮 diff，有变更才 yield（首帧必发）。前端 `stream.ts` 封 `subscribeSummary(onMsg, onError)`；`DashboardPage` 用 `useEffect` 订阅，收到 summary 变更时 `queryClient.invalidateQueries(["hosts"])`，`onError` 时把 `refetchInterval` 恢复为 30s。

- [ ] **Step 4：运行确认通过**

Run: `.venv/bin/pytest tests/test_api_stream.py -v && ( cd frontend && npm test -- --run )`
Expected: PASS

- [ ] **Step 5：提交**

```bash
git add backend/api/stream.py backend/app.py frontend/src/lib/stream.ts frontend/src/pages/DashboardPage.tsx pyproject.toml tests/test_api_stream.py frontend/src/lib/stream.test.ts
git commit -m "feat: SSE /api/stream pushes summary; frontend subscribes with polling fallback"
```

---

### Task 4：标签关联表 `host_tags`，取代 `tags LIKE`

**Goal:** 新增 `host_tags(host_id, tag)` 关联表（迁移时从 `hosts.tags` JSON 回填），标签过滤与 facets 走索引 join，消除 `tags LIKE '%"x"%'` 全表扫；写 host 时同步维护。

**Files:**
- Modify: `backend/schema.sql` / `backend/db.py`（schema v8 + 回填 + `add_host`/`update_host` 维护 + 标签查询）
- Modify: `backend/api/hosts.py:91-96`（tag 过滤改 join）、`backend/api/summary.py`（facets tags 改 distinct）
- Test: `tests/test_db_host_tags.py`、`tests/test_api_hosts_list.py`（tag 过滤结果不变）

**Acceptance Criteria:**
- [ ] schema v8：`host_tags(host_id, tag, PRIMARY KEY(host_id, tag))` + 索引 `(tag)`
- [ ] 迁移从现有 `hosts.tags` JSON 回填，行数 = 各 host tag 数之和
- [ ] `add_host`/`update_host` 改 tags 时同步重建该 host 的 `host_tags`
- [ ] tag 过滤（多值 OR）结果与改动前一致；facets tags 仍为全集去重排序
- [ ] `hosts.tags` JSON 列保留（前端展示仍用它），关联表仅供查询

**Verify:** `.venv/bin/pytest tests/test_db_host_tags.py tests/test_api_hosts_list.py tests/test_api_summary.py -v` → all pass

**Steps:**

- [ ] **Step 1：写失败测试**

```python
# tests/test_db_host_tags.py
from backend.db import init_db, add_host, host_ids_with_any_tag
from backend.models import HostIn

def test_filter_by_tag_uses_join(tmp_path):
    conn = init_db(tmp_path / "db.sqlite")
    a = add_host(conn, HostIn(hostname="a", ssh_target="root@a", tags=["x", "y"]))
    add_host(conn, HostIn(hostname="b", ssh_target="root@b", tags=["z"]))
    ids = host_ids_with_any_tag(conn, ["x", "z"])
    assert set(ids) == {a.id, conn.execute("SELECT id FROM hosts WHERE hostname='b'").fetchone()["id"]}
```

- [ ] **Step 2：运行确认失败**

Run: `.venv/bin/pytest tests/test_db_host_tags.py -v`
Expected: FAIL —— 无 `host_tags` 表 / `host_ids_with_any_tag`。

- [ ] **Step 3：schema + 迁移 + 维护 + 查询**

```sql
-- backend/schema.sql
CREATE TABLE IF NOT EXISTS host_tags (
  host_id INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
  tag     TEXT NOT NULL,
  PRIMARY KEY (host_id, tag)
);
CREATE INDEX IF NOT EXISTS idx_host_tags_tag ON host_tags(tag);
```

```python
# backend/db.py —— v8 迁移:回填
    if version < 8:
        with conn:
            conn.executescript("""CREATE TABLE IF NOT EXISTS host_tags(
              host_id INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
              tag TEXT NOT NULL, PRIMARY KEY(host_id, tag));
              CREATE INDEX IF NOT EXISTS idx_host_tags_tag ON host_tags(tag);""")
            for r in conn.execute("SELECT id, tags FROM hosts").fetchall():
                for t in (json.loads(r["tags"]) if r["tags"] else []):
                    conn.execute("INSERT OR IGNORE INTO host_tags(host_id, tag) VALUES(?,?)", (r["id"], t))
            conn.execute("PRAGMA user_version = 8")
            version = 8

def _sync_host_tags(conn, host_id, tags):
    conn.execute("DELETE FROM host_tags WHERE host_id=?", (host_id,))
    for t in tags:
        conn.execute("INSERT OR IGNORE INTO host_tags(host_id, tag) VALUES(?,?)", (host_id, t))

def host_ids_with_any_tag(conn, tags):
    if not tags:
        return []
    ph = ",".join("?" for _ in tags)
    rows = conn.execute(
        f"SELECT DISTINCT host_id FROM host_tags WHERE tag IN ({ph})", tags).fetchall()
    return [r["host_id"] for r in rows]
```
`add_host`/`update_host` 在写 `hosts.tags` 后调 `_sync_host_tags`（同一事务内）。`hosts.py` tag 过滤改为：`tag` 非空时 `where.append(f"id IN ({','.join('?'*len(ids))})")` 用 `host_ids_with_any_tag` 结果。`summary.py` facets tags 改 `SELECT DISTINCT tag FROM host_tags ORDER BY tag`。

- [ ] **Step 4：运行确认通过**

Run: `.venv/bin/pytest tests/test_db_host_tags.py tests/test_api_hosts_list.py tests/test_api_summary.py -v`
Expected: PASS

- [ ] **Step 5：提交**

```bash
git add backend/schema.sql backend/db.py backend/api/hosts.py backend/api/summary.py tests/test_db_host_tags.py
git commit -m "perf(db): host_tags join table replaces tags LIKE scan for filtering/facets"
```

---

### Task 5：Grafana 仪表盘 + 运维文档

**Goal:** 把 `/metrics` 接入 Grafana，提供一个开箱仪表盘 JSON 与运维文档（告警建议、扩容 runbook），收口可观测性闭环。

**Files:**
- Create: `deploy/grafana/dut-pulse-dashboard.json`
- Create: `docs/observability.md`（指标含义、告警阈值、扩容 runbook，含 Mermaid）
- Modify: `docs/architecture.md`（补可观测性章节链接）

**Acceptance Criteria:**
- [ ] 仪表盘含面板：tick 时延 p50/p95、采集失败率、队列深度、各状态主机数趋势
- [ ] `docs/observability.md` 列出每个指标含义与建议告警（如 tick 时延 > interval 持续 N 分钟）
- [ ] 文档 Mermaid 通过 `mermaid-sop-check`
- [ ] 仪表盘 JSON 可被 Grafana 导入（结构合法）

**Verify:** 人工导入 Grafana 验证面板出图（user-gate 见下）+ `mermaid-sop-check` 通过

**Steps:**

- [ ] **Step 1：用 grafana MCP 查现有数据源/探索面板查询** —— 用 `mcp__grafana__list_datasources` 找 Prometheus 数据源 uid，用 `mcp__grafana__query_prometheus` 验证 `dut_*` 指标可查（需中控机已上报）。

- [ ] **Step 2：编写仪表盘 JSON** —— 5 个面板，PromQL：`histogram_quantile(0.95, rate(dut_tick_duration_seconds_bucket[5m]))`、`rate(dut_sample_failures_total[5m])`、`dut_queue_depth`、`dut_hosts_by_state`。可用 `mcp__grafana__update_dashboard` 创建后导出 JSON 存仓。

- [ ] **Step 3：写 `docs/observability.md`** —— 先 `mermaid-sop-check` 校验图，再落盘。

- [ ] **Step 4：提交**

```bash
git add deploy/grafana/dut-pulse-dashboard.json docs/observability.md docs/architecture.md
git commit -m "docs(obs): grafana dashboard + observability runbook"
```

---

## 验收口径（Phase 4 完成判据）

- [ ] 全量后端 + 前端测试通过：`.venv/bin/pytest && ( cd frontend && npm test -- --run )`
- [ ] `/metrics` 暴露 tick/sample/queue/state 指标（Task 1 测试断言）
- [ ] 批量导入幂等、单行错误不致命（Task 2 测试断言）
- [ ] 前端走 SSE 推送、失败回退轮询（Task 3 测试断言）
- [ ] tag 过滤走关联表 join（Task 4 测试断言）
- [ ] Grafana 仪表盘可导入出图、observability 文档 + Mermaid 通过校验
- [ ] 冒烟通过：`bash scripts/smoke_full.sh`
