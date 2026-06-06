# PG 全链路接管设计

**日期**: 2026-06-06
**目标**: 让中控机 28000 完全跑 PG 后端 —— 自采、读路径、systemd 入口、SQLite 运行时退役。
**最终验收**: `remote-deploy-verify` skill 全套 + 4 项扩展验证。

## 背景

Phase 3 已完成的部分：

- `backend/repo/pg_repo.py` — `PgRepo` 实现完整 `Repo` 协议（含写路径）
- `backend/repo/sqlite_repo.py` — `SqliteRepo` 包装 db.py 的同步实现
- `backend/app_pg.py` — PG-only 读 API，已部署在中控机验证过
- `scripts/migrate_sqlite_to_pg.py` — 历史数据已 5 秒迁完
- `scripts/remote_pg.sh verify` — TimescaleDB 部署 4/4 通过

剩下的 gap：

- `collector.sample_one` / `scheduler.Scheduler` 直吃 `sqlite3.Connection`，无法服务 PG 实例
- `app_pg.py` lifespan 不起 scheduler，PG 实例只读不采
- `deploy/dut-pulse.service` 仍指向 `backend.main:app`（SQLite 入口）

## 整体方案

```mermaid
flowchart TB
    subgraph 改造前
        A1[backend.main:app] --> A2[Scheduler<br/>db_path 直传]
        A2 --> A3[(SQLite)]
        A4[backend.app_pg:app] --> A5[PgRepo 只读]
        A5 --> A6[(PG)]
    end
    subgraph 改造后
        B1[backend.app_pg:app<br/>唯一生产入口] --> B2[Scheduler<br/>repo: Repo]
        B2 --> B3[PgRepo]
        B2 --> B4[Collector<br/>repo: Repo]
        B4 --> B3
        B3 --> B5[(PG + Timescale)]
    end
    A1 -.git 保留.-> B1
    A3 -.文件保留.-> B5
    classDef primary fill:#6C9BD2,stroke:#5B8AC1,color:#fff
    classDef success fill:#7EC699,stroke:#6DB588,color:#fff
    classDef grey    fill:#B0B5BD,stroke:#9FA4AC,color:#fff
    class B1,B2,B3,B4,B5 success
    class A1,A2,A3,A4,A5,A6 grey
```

核心一句：**collector + scheduler 全量切到 Repo 协议**，两个生产入口（`backend.main` 和 `backend.app_pg`）都用同一份 collector/scheduler，只是注入的 Repo 不同。中控机 systemd 改指向 `backend.app_pg:app` + `DUT_PULSE_DSN`。

## 关键决策

| 决策点 | 选定方案 | 拒绝的备选 |
|---|---|---|
| collector/scheduler 改造 | 全量切 Repo（一次到位） | 平行实现 PgCollector / 双写过渡 |
| 切流量方式 | 原地改 `dut-pulse.service`，一次切换 | 双实例同跑 / 保留 `.disabled` 备份 |
| SQLite 退役范围 | 运行时退役，代码保留 | 一并删 / 只生产退役 dev 不动 |
| DSN 供给 | 写入 unit `Environment=` | EnvironmentFile / upgrade 时代生 |

## 子系统设计

### 1. collector 重构

**接口变更**：

```python
# 改造前
async def sample_one(host, executor, conn: sqlite3.Connection, config, *, now=None, commit=True) -> SampleResult

# 改造后
async def sample_one(host, executor, repo: Repo, config, *, now=None) -> SampleResult
```

- 去掉 `commit` 参数：PG 单 statement 自动提交；SqliteRepo 自己内部决定何时 commit。
- 内部所有 `insert_sample(conn, ...)` / `latest_login_ts(conn, ...)` 等改成 `await repo.insert_sample(...)` / `await repo.latest_login_ts(...)`。
- `sample_many` 同步改造，并发逻辑（semaphore）不变；不再有"全部完成后 conn.commit()"语义——每条单写。

**SqliteRepo 适配**：

- `latest_login_ts`、`upsert_boot`、`mark_open_sessions_closed` 这几个 collector 用到的方法可能 sqlite_repo 还没实现，对照 PgRepo 补齐。
- SqliteRepo 内部仍走 db.py 的同步函数；`async def` 包装即可（asyncio.to_thread 视情况）。

### 2. scheduler 重构

**接口变更**：

```python
# 改造前
Scheduler(db_path: str | Path, executor: SshExecutor, *, time_provider=time.time)

# 改造后
Scheduler(repo: Repo, executor: SshExecutor, *, time_provider=time.time)
```

- 移除 `_conn`、`init_db(self.db_path)` 路径。
- `_tick_job`：`get_all_settings(conn)` → `await repo.get_all_settings()`，`list_hosts(conn, enabled_only=True)` → `await repo.list_hosts(enabled_only=True)`。
- `_priority_one`：`get_host(conn, ...)` → `await repo.get_host(...)`。
- `_prune_job`：`prune_old_data(conn, ...)` → `await repo.prune_old_data(...)`（PgRepo 已实现，只清 raw_excerpt；samples 整行删交 Timescale retention）。
- `_rollup_job`：rollup_heatmap 依赖 sqlite conn，且 PG 路径里 `app_pg.py` 现在直接 raw 查 samples 算 heatmap、不需要预聚合。**初版 PgRepo 跑 scheduler 时 rollup_job 跳过**（仅 SqliteRepo 启用）；后续若 PG 规模上来再补 PG 版 rollup。

### 3. app_pg 起 scheduler

```python
# backend/app_pg.py lifespan 增量
async def lifespan(app):
    repo = make_repo(dsn)
    await repo.init()
    app.state.repo = repo

    sched = None
    if os.environ.get("DUT_PULSE_SCHED", "1") == "1":
        from backend.ssh_runner import AsyncSshExecutor
        from backend.scheduler import Scheduler
        sched = Scheduler(repo, AsyncSshExecutor())
        await sched.start()
        app.state.scheduler = sched

    try:
        yield
    finally:
        if sched: await sched.shutdown()
        await repo.close()
```

- `DUT_PULSE_SCHED=0` 用于本地起 PG 实例做读路径自测时跳过 scheduler。
- 生产 unit 不设这个变量（默认起）。

### 4. systemd unit 改写

```ini
[Service]
# 改造前
# Environment=DUT_PULSE_DB=/var/lib/dut-pulse/db.sqlite
# ExecStart=/opt/dut-pulse/.venv/bin/uvicorn backend.main:app ...

# 改造后
Environment=DUT_PULSE_DSN=postgres://dut:PASS@127.0.0.1:5432/dutpulse
ExecStart=/opt/dut-pulse/.venv/bin/uvicorn backend.app_pg:app \
    --host 0.0.0.0 --port 28000 \
    --proxy-headers --forwarded-allow-ips '*' \
    --log-level info
```

- `StateDirectory=dut-pulse` / `ReadWritePaths=/var/lib/dut-pulse` 保留——SQLite 文件留在原地一段时间作回滚兜底。
- DSN 明文写入 unit 文件（unit 文件 0644，包含 root 才能读的密码不是大问题；与 `.env.remote.pg` 同保密级）。
- `scripts/upgrade.sh sync-be` 推送时直接覆盖 unit 文件 → `systemctl daemon-reload && restart`。

### 5. 测试策略

- collector / scheduler 测试：默认仍用 in-memory SqliteRepo（历史 fixture 复用），保证零回归。
- 至少加 1 个 collector 测试用 PgRepo 的 fake 实现（asyncpg 可注入 DSN 走 testcontainers，工作量大；先用 in-memory 模拟也接受），验证 Repo 协议被 collector 正确使用。
- 不刻意为 PG 起测试容器，CI 仍只跑 SqliteRepo 路径——PG 路径靠 remote-deploy-verify 兜底。

## remote-deploy-verify 验证清单

skill 默认 3 项 + 用户指定 4 项扩展：

| # | 项 | 通过标准 |
|---|---|---|
| 1 | tunnel 探活 | `curl localhost:<tunneled>/health` 返 `backend=pg` |
| 2 | 桶数不变量 | summary counts 总和 = total（enabled=true） |
| 3 | 计数对照 | hosts 表 vs SQLite 备份核对（数量级同） |
| 4 | **PG 自采推进** | 重启 + 1 tick 后 `SELECT MAX(ts) FROM samples` 比基线大 |
| 5 | **host_latest 合理** | 抽 1-2 台 host 对比 state 与人肉判断一致 |
| 6 | **systemd / journal** | active running + 5min journal 无 ERROR/Traceback |
| 7 | **frontend 路径** | webapp-testing 走首页 + 主机详情，渲染正常 |

## 风险与缓解

```mermaid
flowchart LR
    R1[scheduler<br/>跑空 / 不采] -->|缓解| M1[journal 5min 监控<br/>+ tick 计数日志]
    R2[Repo 协议 sqlite 适配<br/>有遗漏方法] -->|缓解| M2[task #1 末跑全量 pytest<br/>红线立即回滚]
    R3[PG 写并发<br/>asyncpg pool 撑不住] -->|缓解| M3[max_size=8 已设;<br/>500 host × 60s tick 远低]
    R4[unit 改坏<br/>service 起不来] -->|缓解| M4[git 保留旧 unit;<br/>scripts/remote.sh 一键 revert]
    classDef warning fill:#F0C27A,stroke:#DFB169,color:#fff
    classDef success fill:#7EC699,stroke:#6DB588,color:#fff
    class R1,R2,R3,R4 warning
    class M1,M2,M3,M4 success
```

## 不在本次范围

- 删除 SqliteRepo / db.py / backend.main / backend.app（保留作回滚锚 + 本地 dev 备选）
- PG 版 rollup_heatmap（暂不需要，raw 查询足够；规模上来再补）
- 备份策略（PG dump cron）—— 单独 PR
- 监控告警（Prometheus exporter）—— 单独 PR

## 实施顺序

```mermaid
flowchart LR
    T1[Task 1<br/>collector→Repo] --> T2[Task 2<br/>scheduler→Repo]
    T2 --> T3[Task 3<br/>app_pg 起 scheduler]
    T3 --> T4[Task 4<br/>systemd 切入口]
    T4 --> T5[Task 5<br/>remote-deploy-verify]
    classDef primary fill:#6C9BD2,stroke:#5B8AC1,color:#fff
    class T1,T2,T3,T4,T5 primary
```

每个 task 完成后跑 `.venv/bin/pytest -v` 守住红线。Task 4 完成后立即跑 Task 5 验证。
