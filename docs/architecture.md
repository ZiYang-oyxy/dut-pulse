# Architecture

> 本文档面向开源社区,概述 DUT Pulse 的整体架构、数据流与状态判定。
> 安装步骤见 README;深度调参见各模块源码注释。

## 1. 概述

DUT Pulse 由一个**中心机**(Center)定时 SSH 拉取 N 台**目标主机**(Hosts)的负载、会话、磁盘等指标,在中心机本地完成解析与状态判定,写入 PostgreSQL + TimescaleDB 时间序列(本地仍可用 SQLite 跑 dev),并通过 FastAPI + 静态前端提供仪表盘。

设计哲学:

- **零侵入**:目标主机只需 SSH 可达 + 一条普通用户 shell;无需安装 agent。
- **纯函数判定**:5 状态决策是无副作用纯函数(`backend/state_engine.py`),易测试、易调试。
- **写入即定级**:采样后立刻判定状态并落库,前端只读;读路径不经过 collector。
- **后端可插拔**:数据访问统一走 `Repo` 协议(`backend/repo/`),由 `DUT_PULSE_DSN` 选 SQLite 或 Postgres,上层零感知。
- **单点有状态**:中心机是唯一的有状态节点,目标主机端可被任意替换。

## 2. 架构总览

中心机内含调度器、API、持久层与前端静态产物四件一体;浏览器只与中心机通信,不直连目标主机。生产入口是 `backend.app_pg:app`(PG-only),走连接池 + worker 池架构。

```mermaid
flowchart TB
    subgraph Central["中心机 (FastAPI :28000)"]
        direction TB
        APS["APScheduler<br/>tick + rollup"]:::primary
        WP["Worker 池<br/>(asyncio queue)"]:::primary
        SSHP["SshConnectionPool<br/>per-target 复用"]:::primary
        API["FastAPI 路由<br/>/api/*"]:::primary
        SPA["前端静态产物<br/>frontend/dist"]:::primary
        REPO["Repo 协议<br/>PgRepo / SqliteRepo"]:::success
        APS --> WP
        WP --> SSHP
        WP --> REPO
        API --> REPO
    end

    PG[("PostgreSQL +<br/>TimescaleDB<br/>(samples hypertable)")]:::success
    SQ[("SQLite<br/>dev/回滚锚")]:::grey

    Browser(["浏览器"]):::grey
    H1[/"Host 1"/]:::warning
    H2[/"Host 2"/]:::warning
    HN[/"Host N"/]:::warning

    Browser ==HTTP==> API
    SSHP ==SSH==> H1
    SSHP ==SSH==> H2
    SSHP ==SSH==> HN
    REPO -.prod.-> PG
    REPO -.dev.-> SQ
    SPA -.挂载.-> API

    classDef primary fill:#6C9BD2,stroke:#5B8AC1,color:#fff
    classDef success fill:#7EC699,stroke:#6DB588,color:#fff
    classDef warning fill:#F0C27A,stroke:#DFB169,color:#fff
    classDef grey    fill:#B0B5BD,stroke:#9FA4AC,color:#fff
```

调度器 tick 把所有启用的 Host **入队**(不阻塞等待);常驻一组 worker 从队列取 host 并发采样,经 `SshConnectionPool` 复用 asyncssh 长连接(消除每次握手),拉回 stdout 后在中心机本地完成解析与状态判定。失联机走指数退避,不长期占满 worker。

## 3. 数据流

后端按 "调度 → 采集 → 解析 → 判定 → 持久化 → 暴露" 分层组织,每层只依赖下层,均可独立测试。Phase 1 起,collector 从 `conn` 改为持有 `Repo`,scheduler 把 tick 与采集解耦为入队 + worker 池。

| 层 | 文件 | 输入 | 输出 |
|---|---|---|---|
| 调度 | `backend/scheduler.py` | tick / 优先队列 | 入队 host_id |
| Worker | `backend/scheduler.py` | 队列项 | 调 collector |
| 退避 | `backend/backoff.py` | 失败计数 + last_ts | next_due_ts |
| SSH 池 | `backend/ssh_pool.py` | (target, jump) | 复用 asyncssh 连接 |
| SSH 执行 | `backend/ssh_runner.py` | 命令字符串 | 远端 stdout (RunResult) |
| 解析 | `backend/parser.py` | 远端 stdout | `ParsedSample` |
| 状态判定 | `backend/state_engine.py` | ParsedSample + cfg | `StateDecision` |
| 编排 | `backend/collector.py` | host + cfg + repo | 调四层并写库 |
| 数据访问 | `backend/repo/*` | Repo 协议 | PgRepo / SqliteRepo |
| API | `backend/app_pg.py` / `backend/api/*.py` | HTTP 请求 | JSON 响应 |
| UI | `frontend/src/` | API 数据 | 浏览器渲染 |

`SshExecutor` 是协议(Protocol):生产用 `AsyncSshExecutor`(默认 `pooled=True`,内部走 `SshConnectionPool`);测试注入 `FakeSshExecutor`,因此整条链路都可以在不连真机的情况下端到端测试。`collector` 是唯一的副作用枢纽,串联 SSH → 解析 → 判定 → 写库,并兜底所有异常(永不抛出)。

**批量事务**:`sample_many` 关闭单行提交,所有 host 写完后一次性 `commit()`,把每 tick 数千次 fsync 降到 1 次。

**周期 tick 与 Sample Now** 走同一条 collector 路径 + 同一组 worker;差别只在入队通道:tick 进 normal queue,Sample Now 进 priority queue,worker 优先消费 priority。

## 4. 5 状态判定

| 状态 | UI 名 | 颜色 | 触发条件 |
|---|---|---|---|
| `BUSY`     | 占用 | 红 | 在用证据 ≥ 1 + load 达阈值 |
| `OCCUPIED` | 在用 | 橙 | 在用证据 ≥ 1 + load 未达阈值 |
| `IDLE_R`   | 空跑 | 蓝 | 无在用证据 + load 达阈值(疑似系统任务) |
| `FREE`     | 空闲 | 绿 | 无在用证据 + load 未达阈值 |
| `UNREACH`  | 失联 | 灰 | SSH 失败 / 超时 / 信号全空 |
| `STALE`    | 沉寂 | 虚线 | 距上次 login ≥ `stale_days`(叠加 flag,与主状态正交) |

**在用证据**(任一即视为"在用"):活跃 pts 用户(idle ≤ `active_idle_min`)、pts 前台跑非 shell 命令、detached 用户进程超阈值、tmux/screen 会话且伴随用户进程。本工具不识别 "谁在用",只判断 "机器在不在被使用"。

**BUSY 的 load 触发是双段公式**:

```
load_threshold = max(load_busy_min, load_busy_thr × nproc)
```

小核机看绝对下限 `load_busy_min`(默 4),大核机看比例 `load_busy_thr × nproc`(默 0.1 × nproc),取较大者。例如:

- 8 核机:`max(4, 0.8) = 4` → load_5m ≥ 4 触发
- 192 核机:`max(4, 19.2) = 19.2` → load_5m ≥ 19.2 触发

`nproc` 或 `load_5m` 缺失时退化为 `load_ratio ≥ load_busy_thr`。完整判定逻辑在 `backend/state_engine.py:decide_state()` 这个纯函数里,改语义只动它和对应测试。

## 5. 读路径优化:投影 + 物化 + 分页 + 虚拟滚动

500+ 台规模下,直接每次读全量 `samples` 算当前态/热力会随 host 数线性劣化。Phase 2 引入四层优化:

| 层 | 表 / 实现 | 作用 |
|---|---|---|
| 当前态 | `host_latest`(每台一行,采样时 upsert) | `summary` / `hosts` 列表当前态从主键查,避免 `ROW_NUMBER() OVER (samples)` 全表窗口扫 |
| 热力分桶 | `heatmap_buckets(host_id, window_kind, bucket_start, state)` | 已完整桶物化为主导状态,scheduler 每 10 分钟 rollup;查询时只对最新尾段(1 桶)查原始 samples |
| API 分页 | `GET /api/hosts?limit=&offset=` 带 `total` | 分页发生在 state/tag 过滤之后、heatmap 计算之前,本页才算重聚合 |
| 前端 | `@tanstack/react-virtual` 虚拟滚动 | 300+ 行只渲染视口 + overscan,避免一次性挂载上千 SVG |

`compute_heatmap`(SQLite 路径)与 `app_pg.py` 内联的 PG 路径行为一致:物化优先 + 尾段补算。

## 6. 持久层:PostgreSQL + TimescaleDB(主)/ SQLite(dev)

**生产** 入口 `backend.app_pg:app` 直接走 `PgRepo`(asyncpg 连接池)。`samples` 是 Timescale **hypertable**,按 ts 1 天分块,90 天 retention policy 自动 drop 旧分块,7 天起 compression policy 自动压缩。其余表(`hosts` / `host_latest` / `state_changes` / `sessions` / `boots` / `settings` / `heatmap_buckets`)是普通表,与 SQLite schema 等价(类型映射:`INTEGER`→`BIGINT`/`INTEGER`、`TEXT`→`TEXT`、`REAL`→`DOUBLE PRECISION`、JSON 文本→`JSONB`)。

**dev / 回滚锚** 仍可用 SQLite:不设 `DUT_PULSE_DSN` 时上层默认走 `sqlite:///$DUT_PULSE_DB`;`backend.app:app` 是历史 SQLite-only 入口,继续可用作单元测试与轻量 dev。

**Repo 协议** 是后端无关的数据访问层(`backend/repo/__init__.py`),定义 `add_host`/`insert_sample`/`upsert_host_latest`/`compute_heatmap`/`rollup_heatmap`/`prune_old_data` 等 async 方法。`SqliteRepo` 包装 `backend/db.py` 的现有同步函数;`PgRepo` 用 asyncpg 实现等价 SQL。所有 Repo 方法签名一致,collector / scheduler / API 都只依赖协议。

**DSN 路由**:

```
DUT_PULSE_DSN=postgres://user:pass@host:5432/db   → PgRepo (生产默认)
DUT_PULSE_DSN=sqlite:///./dutpulse.db             → SqliteRepo (dev / 回滚)
未设 DSN                                          → 回退 sqlite:///$DUT_PULSE_DB
```

**回滚预案**:中控机 `/var/lib/dut-pulse/db.sqlite` 仍保留作为锚;PG 异常时把 systemd `Environment=DUT_PULSE_DSN=` 切回 `sqlite:///...` 即回退,无需改代码。

```mermaid
flowchart LR
    subgraph App["backend.app_pg:app"]
        Coll[collector]:::primary
        API[API routes]:::primary
        Sched[scheduler]:::primary
    end
    Repo[(Repo 协议)]:::success
    PG[("PostgreSQL +<br/>TimescaleDB")]:::success
    SQ[("SQLite<br/>dev / 回滚")]:::grey

    Coll --> Repo
    API --> Repo
    Sched --> Repo
    Repo -- DUT_PULSE_DSN=postgres:// --> PG
    Repo -- DUT_PULSE_DSN=sqlite:/// --> SQ

    classDef primary fill:#6C9BD2,stroke:#5B8AC1,color:#fff
    classDef success fill:#7EC699,stroke:#6DB588,color:#fff
    classDef grey    fill:#B0B5BD,stroke:#9FA4AC,color:#fff
```

## 7. 关键模块

| 文件 | 职责 |
|---|---|
| `backend/app_pg.py` | **生产入口**(PG-only):lifespan 起 `PgRepo` + scheduler;summary / hosts / heatmap / settings 路由 |
| `backend/app.py` | 历史 SQLite 入口工厂(dev / 测试用,`executor=None` 时跳过 scheduler) |
| `backend/main.py` | 兼容入口(注入 `AsyncSshExecutor`,SQLite 模式) |
| `backend/scheduler.py` | tick → 入队 + 常驻 worker 池 + 优先队列 + 退避表 + heatmap rollup + daily prune |
| `backend/ssh_pool.py` | `SshConnectionPool`:按 (target, jump) 复用 asyncssh 连接,坏连接自动重建 |
| `backend/ssh_runner.py` | `SshExecutor` 协议;`AsyncSshExecutor`(默认 `pooled=True`)/ `FakeSshExecutor` |
| `backend/backoff.py` | `next_due_ts(consecutive_fail, last_ts, base, cap)` 纯函数:失联机指数退避 |
| `backend/parser.py` | 远端 stdout → `ParsedSample` 结构化字段 |
| `backend/state_engine.py` | 5 状态判定纯函数 |
| `backend/collector.py` | 串联 ssh→parse→decide→写库,`sample_many` 单次提交,供 scheduler 与 CLI 调用 |
| `backend/repo/__init__.py` | `Repo` 协议 + `make_repo(dsn)` 工厂 |
| `backend/repo/sqlite_repo.py` | `SqliteRepo`:包装 `backend/db.py` 同步函数 |
| `backend/repo/pg_repo.py` | `PgRepo`:asyncpg 连接池 + 等价 SQL |
| `backend/repo/pg_schema.sql` | PG schema + Timescale hypertable + retention/compression policy |
| `backend/db.py` | SQLite 数据层(WAL + `PRAGMA user_version` 迁移) |
| `backend/api/*.py` | 历史 SQLite 路径的 5 endpoint(dev/测试),PG 路径见 `app_pg.py` |
| `backend/cli.py` | 管理 CLI(add-host / list-hosts / sample-now) |
| `backend/settings_defaults.py` | 阈值默认值(`ssh_concurrency=64`) |
| `frontend/src/lib/states.ts` | 5 状态 UI 中文名 / 颜色权威源 |
| `frontend/src/components/HostTable.tsx` | 虚拟滚动表格(`@tanstack/react-virtual`) |
| `frontend/src/pages/` | 3 页:Dashboard / Host Detail / Settings |
| `scripts/migrate_sqlite_to_pg.py` | SQLite → PG 一次性历史回填(幂等) |
| `scripts/remote_pg.sh` | 在中控机起 / 维护 TimescaleDB 容器 |

API(全部挂 `/api`):`GET /api/summary`、`GET /api/facets`、`GET /api/hosts`(支持 `?window/?state/?category/?group/?tag/?q/?limit/?offset`)、`GET /api/hosts/{id}`、`POST /api/hosts/{id}/sample-now`、`GET|PATCH /api/settings`。前端三页:`/`、`/hosts/:id`、`/settings`。

## 8. DB Schema(主要表)

| 表 | 用途 | 关键字段 |
|---|---|---|
| `hosts` | 目标主机清单 | `id`, `hostname`, `ssh_target`, `jump_target`, `category`, `group_name`, `tags`(JSONB/JSON), `enabled` |
| `samples` | 时间序列采样(PG 为 Timescale hypertable) | `host_id`, `ts`, `state`, `reachable`, `load_5m`, `nproc`, `load_ratio`, `disk_root_pct`, `mem_used_pct`, `active_users`, `error`, `reasons_json` |
| `host_latest` | **每台一行**最新采样投影(PK=host_id) | 与 samples 同字段子集;采样时 upsert,读路径主键查 |
| `heatmap_buckets` | 热力分桶物化 | `host_id`, `window_kind`(24h/7d/30d), `bucket_start`, `state`,PK 三列 |
| `state_changes` | 状态切换事件 | `host_id`, `ts`, `from_state`, `to_state`, `who` |
| `sessions` | 用户登录会话 | `host_id`, `user`, `from_ip`, `tty`, `login_ts`, `logout_ts` |
| `boots` | 重启事件 | `host_id`, `boot_ts` |
| `settings` | 可热加载阈值 | `key`, `value`(JSON) |

**SQLite 迁移**:`PRAGMA user_version` 单调递增,只前进、无回滚;`schema.sql` 是初始 schema,后续迁移在 `backend/db.py:_migrate()`(v6 加 `host_latest`、v7 加 `heatmap_buckets`)。

**PG 保留**:`samples` 由 Timescale `add_retention_policy('samples', 90 days)` 自动整块 drop;`raw_excerpt` 24h 清理仍由应用层 prune 处理(retention 是整行删除,粒度不够细)。SQLite 后端的 prune 仍是每日 `DELETE samples WHERE ts < now-90d`。

## 9. 部署拓扑

```
┌──────── 中心机 (Center, e.g. 192.0.2.5) ────────────────┐
│  systemd dut-pulse.service                               │
│    └─ uvicorn backend.app_pg:app --port 28000            │
│        ├─ APScheduler (tick + heatmap rollup + prune)   │
│        ├─ asyncio worker 池 (并发 = ssh_concurrency)     │
│        ├─ SshConnectionPool (asyncssh 长连接复用)        │
│        └─ PgRepo → asyncpg pool → 127.0.0.1:5432         │
│                                                          │
│  Docker 容器 dut-pulse-pg (timescale/timescaledb:pg16):  │
│    └─ /data00/.../dut-pulse-pg-data (volume)             │
│  SQLite at /var/lib/dut-pulse/db.sqlite (回滚锚)         │
│  Web UI: http://<center-host>:28000                      │
└────┬─────────────────────────────────────────────────────┘
     │ ssh admin@<host>     (可选 ProxyJump)
     ├─→ Host host-01 (192.0.2.10)
     ├─→ Host host-02 (192.0.2.11)
     └─→ ... 任意数量
```

中心机要求:

- Debian 12 / Ubuntu 22.04+,有 `python3 / npm / git / curl / systemd / docker`
- 部署用户(由环境变量 `DUT_USER` 指定,例如 `admin`)对每台目标主机有 `ssh <user>@<host>` 免密(`scripts/setup_dut_keys.sh`)
- TimescaleDB 容器(`scripts/remote_pg.sh up`),DSN 注入 systemd `Environment=DUT_PULSE_DSN=postgres://...`

目标主机要求:

- SSH 可达
- 一条普通用户 shell(无需 sudo,只要能跑 `ps` / `uptime` / `df`)

跳板机场景(部分目标主机不可直连):用 asyncssh 原生 ProxyJump,详见 README "跳板机场景" 段。

## 10. 配置项

阈值(`backend/settings_defaults.py`)分两类:

**可热加载**(Settings 页改,即时生效;经 `PATCH /api/settings`,scheduler 下次 tick 即生效):

- `load_busy_thr`(默 0.1):BUSY 的 load 比例触发线
- `load_busy_min`(默 4):BUSY 的 load 绝对下限
- `active_idle_min`(默 600 秒):活跃用户的空闲阈值
- `stale_days`(默 7):STALE 触发天数
- `ssh_concurrency`(默 **64**):worker 池并发上限(Phase 1 由 16 提升)

**需直改 DB**(本来就少改,设计上不暴露 UI):

- `user_proc_cpu_pct`(默 10):detached 用户进程升 BUSY 的 CPU 阈值
- `user_proc_rss_mib`(默 1024):同上,RSS 阈值

**环境变量**:

- `DUT_PULSE_DSN`(生产):`postgres://user:pass@host:5432/db` 选 PG 后端;未设则回退 SQLite
- `DUT_PULSE_DB`(SQLite 后端):DB 文件路径,默认 `/var/lib/dut-pulse/db.sqlite`;dev 显式指向可写路径(如 `./dutpulse.db`)
- `DUT_PULSE_SCHED`(可选):`0` 跳过 scheduler 起 read-only(本地起读路径自测用)

## 11. 测试

```bash
.venv/bin/pytest -v                          # 后端单元 + 集成
.venv/bin/pytest tests/test_state_engine.py  # 单文件
.venv/bin/pytest tests/repo/                 # Repo 协议两后端等价(PG 需 DUT_PULSE_TEST_DSN)
( cd frontend && npm test -- --run )         # 前端 vitest

bash scripts/smoke_api.sh        # 临时 uvicorn + 5 endpoint
bash scripts/smoke_frontend.sh   # 前端构建 + serve
bash scripts/smoke_full.sh       # 完整端到端验收
```

测试默认 `asyncio_mode="auto"`(pytest-asyncio),async 测试无需显式标记。SSH 用 `FakeSshExecutor` 注入,SQLite 用 `:memory:`(不启用 WAL)。`backend.app:create_app(executor=None)` 模式跳过 scheduler / SSH,适合纯 schema / 只读测试。Repo 测试用 `make_repo(sqlite:///...)` 默认跑;设置 `DUT_PULSE_TEST_DSN=postgres://...` 时同一组断言对 PG 也跑一遍,保证两后端语义一致。
