# Phase 3：持久化迁移 —— PostgreSQL + TimescaleDB

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers-extended-cc:subagent-driven-development (recommended) or superpowers-extended-cc:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把时间序列持久层从单文件 SQLite 迁移到 PostgreSQL + TimescaleDB，解除"单写入串行化 + 6500 万行单表 + 文件不缩"的天花板，支持 500+ 台长期采样与并发读写。

**Architecture:** 引入数据访问后端抽象 `Repo` 协议（SQLite 实现保留为 dev/小规模默认，Postgres 实现为生产），由 `DUT_PULSE_DSN` 选择后端。`samples` 作为 Timescale hypertable 按时间分区，自动压缩 + 保留策略替代手写 prune；`host_latest`/`heatmap_buckets`/`sessions`/`boots`/`state_changes`/`settings`/`hosts` 为普通表。迁移走"schema 移植 → 双写灰度 → 历史回填 → 切读 → 退役 SQLite"五步，每步可独立回滚。

**Tech Stack:** PostgreSQL 16 + TimescaleDB / asyncpg / SQL（保持手写，不引 ORM）/ pytest + 临时 PG（testcontainers 或本地 PG fixture）。

**前置依赖：** Phase 1（批量事务/连接池）与 Phase 2（`host_latest`/`heatmap_buckets` 投影/物化表）已落地 —— 本阶段迁移的是这些已稳定的 schema。

---

### Task 1：`Repo` 数据访问协议抽象

**Goal:** 抽出后端无关的数据访问协议 `Repo`，把现有 `db.py` 函数收敛为 `SqliteRepo` 方法，使上层（collector/api/scheduler）只依赖协议，不再直接 `import backend.db` 的散函数。

**Files:**
- Create: `backend/repo/__init__.py`（`Repo` 协议 + 工厂 `make_repo(dsn)`）
- Create: `backend/repo/sqlite_repo.py`（包装现有 `db.py`）
- Test: `tests/repo/test_sqlite_repo.py`

**Acceptance Criteria:**
- [ ] `Repo` 协议覆盖现有所有 DB 操作（hosts CRUD、insert_sample、host_latest、sessions、boots、state_changes、settings、heatmap rollup、prune、各 heatmap 聚合）
- [ ] `SqliteRepo` 通过现有 `tests/test_db_*.py` 等价行为（包装层不改语义）
- [ ] `make_repo("sqlite:///path")` → `SqliteRepo`；未知 scheme 抛 `ValueError`
- [ ] 所有 Repo 方法为 `async`（为 Postgres 后端铺路；SQLite 实现内部同步执行）

**Verify:** `.venv/bin/pytest tests/repo/test_sqlite_repo.py -v` → all pass

**Steps:**

- [ ] **Step 1：写失败测试** —— 对 `SqliteRepo` 做与 `db.py` 等价的端到端断言（建库→加 host→采样→读 latest→prune）。

```python
# tests/repo/test_sqlite_repo.py
import pytest
from backend.repo import make_repo
from backend.models import HostIn, SampleIn

async def test_sqlite_repo_roundtrip(tmp_path):
    repo = make_repo(f"sqlite:///{tmp_path/'db.sqlite'}")
    await repo.init()
    h = await repo.add_host(HostIn(hostname="h", ssh_target="root@h"))
    await repo.insert_sample(h.id, SampleIn(ts=1000, reachable=True, state="FREE"))
    latest = await repo.get_host_latest_map([h.id])
    assert latest[h.id]["state"] == "FREE"
    await repo.close()

def test_unknown_scheme():
    with pytest.raises(ValueError):
        make_repo("mysql://x")
```

- [ ] **Step 2：运行确认失败**

Run: `.venv/bin/pytest tests/repo/test_sqlite_repo.py -v`
Expected: FAIL —— `backend.repo` 不存在。

- [ ] **Step 3：定义协议 + SQLite 包装**

```python
# backend/repo/__init__.py
from __future__ import annotations
from typing import Any, Protocol
from backend.models import HostIn, HostOut, HostPatch, SampleIn, SampleRow

class Repo(Protocol):
    async def init(self) -> None: ...
    async def close(self) -> None: ...
    async def add_host(self, host: HostIn) -> HostOut: ...
    async def list_hosts(self, *, enabled_only: bool = False) -> list[HostOut]: ...
    async def get_host(self, host_id: int) -> HostOut | None: ...
    async def update_host(self, host_id: int, patch: HostPatch) -> HostOut | None: ...
    async def delete_host(self, host_id: int) -> bool: ...
    async def insert_sample(self, host_id: int, s: SampleIn) -> int: ...
    async def latest_sample(self, host_id: int) -> SampleRow | None: ...
    async def upsert_host_latest(self, host_id: int, **fields: Any) -> None: ...
    async def get_host_latest_map(self, host_ids: list[int]) -> dict[int, dict]: ...
    async def record_state_change(self, host_id: int, ts: int, from_state, to_state, who=None) -> int: ...
    async def list_state_changes(self, host_id: int, *, since=None, limit=1000) -> list[dict]: ...
    async def upsert_session(self, host_id: int, **fields: Any) -> None: ...
    async def latest_login_ts(self, host_id: int) -> int | None: ...
    async def recent_sessions(self, host_id: int, *, limit=10) -> list[dict]: ...
    async def upsert_boot(self, host_id: int, boot_ts: int) -> None: ...
    async def get_all_settings(self) -> dict[str, Any]: ...
    async def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]: ...
    async def compute_heatmap(self, host_ids, window, now) -> dict[int, list[str]]: ...
    async def compute_vacancy_rate(self, host_ids, window, now) -> dict[int, float | None]: ...
    async def compute_login_heatmap(self, host_ids, window, now) -> dict[int, list[int]]: ...
    async def compute_reboot_heatmap(self, host_ids, window, now) -> dict[int, list[int]]: ...
    async def rollup_heatmap(self, *, window: str, now: int) -> None: ...
    async def prune_old_data(self, **kw: Any) -> Any: ...

def make_repo(dsn: str) -> Repo:
    if dsn.startswith("sqlite://"):
        from backend.repo.sqlite_repo import SqliteRepo
        return SqliteRepo(dsn)
    if dsn.startswith(("postgres://", "postgresql://")):
        from backend.repo.pg_repo import PgRepo
        return PgRepo(dsn)
    raise ValueError(f"unsupported DSN scheme: {dsn}")
```

`SqliteRepo`：构造时解析路径，`init()` 调 `backend.db.init_db`，各方法把 `backend.db` 同步函数包一层（必要时 `asyncio.to_thread` 或直接调用 —— SQLite 调用快，可直接同步执行后 `return`）。

- [ ] **Step 4：运行确认通过**

Run: `.venv/bin/pytest tests/repo/test_sqlite_repo.py -v`
Expected: PASS

- [ ] **Step 5：提交**

```bash
git add backend/repo/ tests/repo/test_sqlite_repo.py
git commit -m "refactor(repo): introduce Repo protocol with SqliteRepo wrapping db.py"
```

---

### Task 2：上层接入 `Repo`（collector / api / scheduler）

**Goal:** collector、API 依赖、scheduler 从直接调 `backend.db` 改为通过 `Repo`，注入点统一到 `app.state.repo`，使后续换 Postgres 后端零侵入上层。

**Files:**
- Modify: `backend/collector.py`、`backend/scheduler.py`、`backend/deps.py`、`backend/app.py`、`backend/main.py`
- Modify: `backend/api/*.py`（用 `get_repo` 依赖替代 `get_conn`）
- Test: 现有 `tests/test_collector.py` / `tests/test_api_*.py` 改造为注入 `SqliteRepo`，行为不变

**Acceptance Criteria:**
- [ ] `create_app(dsn=..., executor=...)` 接受 DSN；`app.state.repo` 在 lifespan 建好
- [ ] API 路由通过 `get_repo` 依赖取 repo（`await` 调用）
- [ ] collector/scheduler 接收 `repo` 而非 `conn`
- [ ] 现有 API/collector 测试在注入 `SqliteRepo` 后全绿

**Verify:** `.venv/bin/pytest -v` → all pass

**Steps:**

- [ ] **Step 1：调整测试注入** —— `tests/conftest.py` 的 client fixture 改为 `create_app(dsn=f"sqlite:///{tmp}", executor=Fake())`。先红后绿。

- [ ] **Step 2：运行确认失败**

Run: `.venv/bin/pytest tests/test_api_summary.py -v`
Expected: FAIL —— `create_app` 尚未接受 `dsn`/`repo`。

- [ ] **Step 3：改注入链** —— `app.py:create_app` 增加 `dsn` 参数（与 `db_path` 二选一，向后兼容：`db_path` 内部转 `sqlite:///`）；lifespan 内 `repo = make_repo(dsn); await repo.init(); app.state.repo = repo`。`deps.py` 加 `get_repo(request) -> Repo`。各 API 路由签名 `repo: Repo = Depends(get_repo)`，把同步 `conn.execute` 替换为 `await repo.xxx(...)`。collector `sample_one(host, executor, repo, config)`，scheduler 持 `repo`。

- [ ] **Step 4：运行确认通过**

Run: `.venv/bin/pytest -v`
Expected: PASS（全套）

- [ ] **Step 5：提交**

```bash
git add backend/ tests/
git commit -m "refactor: route collector/api/scheduler through Repo instead of raw sqlite conn"
```

---

### Task 3：PG schema + TimescaleDB hypertable

**Goal:** 编写 Postgres 版 schema（与 SQLite 等价 + Timescale 扩展），`samples` 转 hypertable 按时间分区，配置压缩 + 保留策略。

**Files:**
- Create: `backend/repo/pg_schema.sql`
- Create: `deploy/postgres/docker-compose.yml`（本地/测试用 timescaledb 镜像）
- Create: `docs/deploy-postgres.md`（部署说明，含 Mermaid 拓扑）
- Test: `tests/repo/test_pg_schema.py`（连临时 PG 建表并断言 hypertable 存在）

**Acceptance Criteria:**
- [ ] 所有表在 PG 建成：`hosts`/`samples`/`host_latest`/`state_changes`/`sessions`/`boots`/`settings`/`heatmap_buckets`
- [ ] `samples` 为 hypertable（`timescaledb_information.hypertables` 可查到）
- [ ] 配置 90 天保留策略（`add_retention_policy`）与压缩策略（`add_compression_policy`）
- [ ] `state` 列约束含 5 状态；索引 `(host_id, ts DESC)` 存在
- [ ] `docs/deploy-postgres.md` 的 Mermaid 图通过 `mermaid-sop-check`

**Verify:** `.venv/bin/pytest tests/repo/test_pg_schema.py -v` → pass（需可用 PG；无 PG 时 skip 并打标记）

**Steps:**

- [ ] **Step 1：写失败测试**（连接 `DUT_PULSE_TEST_DSN`，缺省 skip）

```python
# tests/repo/test_pg_schema.py
import os, pytest
pytestmark = pytest.mark.skipif(not os.environ.get("DUT_PULSE_TEST_DSN"), reason="no test PG")

async def test_samples_is_hypertable():
    import asyncpg
    dsn = os.environ["DUT_PULSE_TEST_DSN"]
    conn = await asyncpg.connect(dsn)
    sql = (open("backend/repo/pg_schema.sql").read())
    await conn.execute(sql)
    row = await conn.fetchrow(
        "SELECT * FROM timescaledb_information.hypertables WHERE hypertable_name='samples'")
    assert row is not None
    await conn.close()
```

- [ ] **Step 2：运行确认失败**（有 PG 时 FAIL：无 schema 文件）

Run: `DUT_PULSE_TEST_DSN=postgres://... .venv/bin/pytest tests/repo/test_pg_schema.py -v`
Expected: FAIL（或无 PG 时 SKIP）

- [ ] **Step 3：写 PG schema**

```sql
-- backend/repo/pg_schema.sql
CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE TABLE IF NOT EXISTS hosts (
  id BIGGENERATED... -- 等价 SQLite,id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY
  hostname TEXT NOT NULL, ssh_target TEXT NOT NULL UNIQUE, jump_target TEXT,
  category TEXT, group_name TEXT, tags JSONB, enabled BOOLEAN NOT NULL DEFAULT TRUE,
  notes TEXT, created_at BIGINT NOT NULL, updated_at BIGINT NOT NULL
);

CREATE TABLE IF NOT EXISTS samples (
  id BIGINT GENERATED ALWAYS AS IDENTITY,
  host_id BIGINT NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
  ts BIGINT NOT NULL, reachable BOOLEAN NOT NULL,
  load_5m DOUBLE PRECISION, nproc INTEGER, load_ratio DOUBLE PRECISION,
  cpu_idle_pct DOUBLE PRECISION, mem_used_pct DOUBLE PRECISION, disk_root_pct INTEGER,
  active_users INTEGER, min_idle_sec INTEGER, top_user TEXT, top_user_from TEXT,
  raw_excerpt TEXT,
  state TEXT NOT NULL CHECK (state IN ('BUSY','OCCUPIED','IDLE_R','FREE','UNREACH')),
  error TEXT, reasons_json JSONB,
  PRIMARY KEY (id, ts)
);
SELECT create_hypertable('samples', by_range('ts', 86400::BIGINT), if_not_exists => TRUE);
CREATE INDEX IF NOT EXISTS idx_samples_host_ts ON samples(host_id, ts DESC);

-- host_latest / state_changes / sessions / boots / settings / heatmap_buckets：
-- 与 SQLite schema 等价(类型映射:INTEGER→BIGINT/INTEGER,TEXT→TEXT,REAL→DOUBLE PRECISION,
-- JSON 文本→JSONB)。sessions 唯一键、boots 唯一键、heatmap_buckets 复合主键照搬。

-- 保留 + 压缩(替代手写 prune)
SELECT add_retention_policy('samples', INTERVAL '90 days', if_not_exists => TRUE);
ALTER TABLE samples SET (timescaledb.compress, timescaledb.compress_segmentby = 'host_id');
SELECT add_compression_policy('samples', INTERVAL '7 days', if_not_exists => TRUE);
```
（`raw_excerpt` 的 24h 清理仍由应用层 prune 处理，因 retention policy 是整行删除。）
写 `deploy/postgres/docker-compose.yml`（`timescale/timescaledb:latest-pg16`）与 `docs/deploy-postgres.md`（先过 `mermaid-sop-check`）。

- [ ] **Step 4：运行确认通过**

Run: `DUT_PULSE_TEST_DSN=postgres://... .venv/bin/pytest tests/repo/test_pg_schema.py -v`
Expected: PASS

- [ ] **Step 5：提交**

```bash
git add backend/repo/pg_schema.sql deploy/postgres/ docs/deploy-postgres.md tests/repo/test_pg_schema.py
git commit -m "feat(pg): timescale hypertable schema + retention/compression policies"
```

---

### Task 4：`PgRepo` 实现

**Goal:** 用 asyncpg 实现 `Repo` 协议全部方法，连接池化，SQL 与 SQLite 语义对齐（占位符 `$1`、`ON CONFLICT`、JSONB、窗口函数）。

**Files:**
- Create: `backend/repo/pg_repo.py`
- Modify: `pyproject.toml`（加 `asyncpg>=0.29`）
- Test: `tests/repo/test_pg_repo.py`（与 `test_sqlite_repo.py` 同一组断言，参数化跑两后端）

**Acceptance Criteria:**
- [ ] `PgRepo` 通过与 `SqliteRepo` 相同的 roundtrip 测试（参数化 fixture）
- [ ] 连接池（`asyncpg.create_pool`）在 `init()` 建、`close()` 关
- [ ] heatmap dominant、vacancy、summary 计数在 PG 上结果与 SQLite 一致
- [ ] `update_settings` 的 upsert、`upsert_session`/`upsert_boot` 的 `ON CONFLICT` 行为一致

**Verify:** `DUT_PULSE_TEST_DSN=... .venv/bin/pytest tests/repo/ -v` → all pass

**Steps:**

- [ ] **Step 1：参数化测试** —— 把 `test_sqlite_repo.py` 的断言抽到共享函数，`tests/repo/test_pg_repo.py` 用 PG DSN 跑同一组（无 PG skip）。

- [ ] **Step 2：运行确认失败**

Run: `DUT_PULSE_TEST_DSN=... .venv/bin/pytest tests/repo/test_pg_repo.py -v`
Expected: FAIL —— `backend.repo.pg_repo` 不存在。

- [ ] **Step 3：实现 `PgRepo`** —— 关键点：

```python
# backend/repo/pg_repo.py 要点
class PgRepo:
    def __init__(self, dsn: str):
        self._dsn = dsn.replace("postgresql://", "postgres://")
        self._pool = None
    async def init(self):
        import asyncpg
        self._pool = await asyncpg.create_pool(self._dsn, min_size=2, max_size=16)
        async with self._pool.acquire() as c:
            await c.execute(open("backend/repo/pg_schema.sql").read())  # 幂等
    async def insert_sample(self, host_id, s):
        async with self._pool.acquire() as c:
            row = await c.fetchrow(
                "INSERT INTO samples(host_id, ts, reachable, state, ...) "
                "VALUES($1,$2,$3,$4,...) RETURNING id", host_id, s.ts, s.reachable, s.state, ...)
            return row["id"]
    # heatmap dominant:同 _PRIO_CASE 思路,占位符换 $n;
    # tags 用 JSONB,facets/tag 过滤用 `tags @> $1::jsonb` 或 `tags ? $1`(可加 GIN 索引,顺带解决 Phase1#14 LIKE 问题)。
```
heatmap/vacancy/login/reboot 四个聚合 SQL 直接移植 `backend/api/heatmap.py` 的语句到 PgRepo（占位符 + 类型转换）。

- [ ] **Step 4：运行确认通过**

Run: `DUT_PULSE_TEST_DSN=... .venv/bin/pytest tests/repo/ -v`
Expected: PASS（sqlite + pg 两后端同套断言）

- [ ] **Step 5：提交**

```bash
git add backend/repo/pg_repo.py pyproject.toml tests/repo/test_pg_repo.py
git commit -m "feat(pg): implement PgRepo (asyncpg) passing shared repo test suite"
```

---

### Task 5：双写灰度 + 历史回填脚本

**Goal:** 提供"SQLite → PG"的一次性历史回填脚本与可选双写开关，使切换可灰度、可回滚。

**Files:**
- Create: `scripts/migrate_sqlite_to_pg.py`（批量读 SQLite、批量 COPY 进 PG）
- Create: `backend/repo/dual_repo.py`（可选：写走两后端、读走主后端，用于灰度期对比）
- Test: `tests/repo/test_migrate_backfill.py`

**Acceptance Criteria:**
- [ ] 回填脚本把 SQLite 全部 `hosts`/`samples`/`sessions`/`boots`/`state_changes`/`settings`/`host_latest` 复制进 PG，行数一致
- [ ] 回填幂等：重复跑不产生重复（按业务唯一键去重 / upsert）
- [ ] `DualRepo` 写两边、读主边；任一写失败记录告警但不阻断主边（灰度安全）
- [ ] 回填后随机抽若干 host 的 summary/heatmap 在两后端结果一致

**Verify:** `DUT_PULSE_TEST_DSN=... .venv/bin/pytest tests/repo/test_migrate_backfill.py -v` → pass

**Steps:**

- [ ] **Step 1：写失败测试** —— seed 一个 SQLite 库，回填到 PG，断言关键表行数与抽样一致。

- [ ] **Step 2：运行确认失败**

Run: `DUT_PULSE_TEST_DSN=... .venv/bin/pytest tests/repo/test_migrate_backfill.py -v`
Expected: FAIL —— 脚本不存在。

- [ ] **Step 3：实现回填脚本** —— 分批 `SELECT` SQLite → asyncpg `copy_records_to_table` / 批量 upsert 进 PG。顺序：hosts 先（拿到 id 映射；若保留原 id 则关闭 IDENTITY 用显式 id），再 samples（按 ts 升序分批），最后投影/物化表（也可回填后用 `rollup_heatmap` 重算）。`DualRepo` 包两个 Repo，`insert_*` 调两边、读方法只调 primary。

- [ ] **Step 4：运行确认通过**

Run: `DUT_PULSE_TEST_DSN=... .venv/bin/pytest tests/repo/test_migrate_backfill.py -v`
Expected: PASS

- [ ] **Step 5：提交**

```bash
git add scripts/migrate_sqlite_to_pg.py backend/repo/dual_repo.py tests/repo/test_migrate_backfill.py
git commit -m "feat(migrate): sqlite->pg backfill script + optional dual-write repo for cutover"
```

---

### Task 6：切换生产 DSN + 部署与文档

**Goal:** 生产入口由 `DUT_PULSE_DSN` 驱动选 PG 后端，更新 systemd / 部署脚本 / 文档，prune cron 在 PG 后端降级为仅清 `raw_excerpt`（行级保留交给 retention policy）。

**Files:**
- Modify: `backend/main.py`（读 `DUT_PULSE_DSN`，缺省回退 `sqlite:///$DUT_PULSE_DB`）
- Modify: `deploy/dut-pulse.service`、`scripts/install.sh`/`upgrade.sh`（PG 依赖与 env）
- Modify: `backend/scheduler.py`（PG 后端时 `_prune_job` 只 strip raw_excerpt）
- Modify: `docs/architecture.md`（持久层章节）、`CLAUDE.md`（命令/约定）
- Test: `tests/test_main_compose.py`（DSN 路由）、冒烟

**Acceptance Criteria:**
- [ ] `DUT_PULSE_DSN=postgres://...` 时 `app.state.repo` 为 `PgRepo`
- [ ] 未设 DSN 时回退 SQLite（dev 不破）
- [ ] PG 后端下 prune 不再整表 `DELETE samples`（由 retention policy 接管），仅 strip raw
- [ ] 文档更新且 Mermaid 过 `mermaid-sop-check`
- [ ] `bash scripts/smoke_full.sh`（SQLite 后端）通过；PG 后端走 `docs/deploy-postgres.md` 手测清单

**Verify:** `.venv/bin/pytest tests/test_main_compose.py -v && bash scripts/smoke_full.sh` → pass

**Steps:**

- [ ] **Step 1：写 DSN 路由测试**

```python
# tests/test_main_compose.py 追加
def test_dsn_selects_pg(monkeypatch):
    monkeypatch.setenv("DUT_PULSE_DSN", "postgres://u@localhost/db")
    from backend.repo import make_repo
    assert type(make_repo("postgres://u@localhost/db")).__name__ == "PgRepo"
```

- [ ] **Step 2：运行确认失败**

Run: `.venv/bin/pytest tests/test_main_compose.py -v`
Expected: FAIL 直到 main 接 DSN。

- [ ] **Step 3：接 DSN + 部署** —— `main._build_app`：`dsn = os.environ.get("DUT_PULSE_DSN") or f"sqlite:///{db_path}"; create_app(dsn=dsn, executor=...)`。scheduler `_prune_job` 按 `repo` 类型分支。更新 systemd `Environment=DUT_PULSE_DSN=...`、install/upgrade 脚本（提示安装/连接 PG）、`docs/architecture.md` 持久层段（含新拓扑 Mermaid）、`CLAUDE.md`。

- [ ] **Step 4：运行确认通过**

Run: `.venv/bin/pytest tests/test_main_compose.py -v && bash scripts/smoke_full.sh`
Expected: PASS

- [ ] **Step 5：提交**

```bash
git add backend/main.py backend/scheduler.py deploy/ scripts/ docs/ CLAUDE.md tests/test_main_compose.py
git commit -m "feat: select persistence backend via DUT_PULSE_DSN; PG retention via timescale policy"
```

---

## 验收口径（Phase 3 完成判据）

- [ ] SQLite 与 PG 两后端跑同一组 Repo 测试全绿（`tests/repo/`）
- [ ] `samples` 在 PG 为 hypertable，保留 + 压缩策略生效
- [ ] 回填脚本行数/抽样一致、可幂等重跑
- [ ] 生产可经 `DUT_PULSE_DSN` 切 PG，dev 仍默认 SQLite
- [ ] 全量后端测试通过（SQLite 后端）：`.venv/bin/pytest`
- [ ] 部署文档 + Mermaid 通过 `mermaid-sop-check`

> **回滚预案**：切读后保留 SQLite 文件与双写 N 天；PG 异常时把 `DUT_PULSE_DSN` 切回 `sqlite:///...` 即回退，无需改代码。
