# Architecture

> 本文档面向开源社区,概述 DUT Pulse 的整体架构、数据流与状态判定。
> 安装步骤见 README;深度调参见各模块源码注释。

## 1. 概述

DUT Pulse 由一个**中心机**(Center)定时 SSH 拉取 N 台**目标主机**(Hosts)的负载、会话、磁盘等指标,在中心机本地完成解析与状态判定,写入 PostgreSQL + TimescaleDB 时间序列,并通过 FastAPI + 静态前端提供仪表盘。

设计哲学:

- **零侵入**:目标主机只需 SSH 可达 + 一条普通用户 shell;无需安装 agent。
- **纯函数判定**:5 状态决策是无副作用纯函数(`backend/state_engine.py`),易测试、易调试。
- **写入即定级**:采样后立刻判定状态并落库,前端只读;读路径不经过 collector。
- **数据访问统一抽象**:走 `Repo` 协议(`backend/repo/`)封装,当前唯一实现是 `PgRepo`(asyncpg + Timescale),易于将来扩展。
- **单点有状态**:中心机是唯一的有状态节点,目标主机端可被任意替换。

## 2. 架构总览

中心机内含调度器、API、持久层与前端静态产物四件一体;浏览器只与中心机通信,不直连目标主机。唯一入口是 `backend.app:app`(PG-only),走连接池 + worker 池架构。

```mermaid
flowchart TB
    subgraph Central["中心机 (FastAPI :28000)"]
        direction TB
        APS["APScheduler<br/>tick + prune"]:::primary
        WP["Worker 池<br/>(asyncio queue)"]:::primary
        SSHP["SshConnectionPool<br/>per-target 复用"]:::primary
        API["FastAPI 路由<br/>/api/*"]:::primary
        SPA["前端静态产物<br/>frontend/dist"]:::primary
        REPO["Repo 协议<br/>PgRepo"]:::success
        APS --> WP
        WP --> SSHP
        WP --> REPO
        API --> REPO
    end

    PG[("PostgreSQL +<br/>TimescaleDB<br/>(samples hypertable)")]:::success

    Browser(["浏览器"]):::grey
    H1[/"Host 1"/]:::warning
    H2[/"Host 2"/]:::warning
    HN[/"Host N"/]:::warning

    Browser ==HTTP==> API
    SSHP ==SSH==> H1
    SSHP ==SSH==> H2
    SSHP ==SSH==> HN
    REPO ==> PG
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
| 数据访问 | `backend/repo/*` | Repo 协议 | PgRepo (asyncpg) |
| API | `backend/app.py` 内联路由 | HTTP 请求 | JSON 响应 |
| UI | `frontend/src/` | API 数据 | 浏览器渲染 |

`SshExecutor` 是协议(Protocol):生产用 `AsyncSshExecutor`(默认 `pooled=True`,内部走 `SshConnectionPool`);测试注入 `FakeSshExecutor`,因此整条链路都可以在不连真机的情况下端到端测试。`collector` 是唯一的副作用枢纽,串联 SSH → 解析 → 判定 → 写库,并兜底所有异常(永不抛出)。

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

## 5. 读路径优化:投影 + 分页 + 虚拟滚动

500+ 台规模下,直接每次读全量 `samples` 算当前态/热力会随 host 数线性劣化。引入三层优化:

| 层 | 表 / 实现 | 作用 |
|---|---|---|
| 当前态 | `host_latest`(每台一行,采样时 upsert) | `summary` / `hosts` 列表当前态从主键查,避免 `ROW_NUMBER() OVER (samples)` 全表窗口扫 |
| API 分页 | `GET /api/hosts?limit=&offset=` 带 `total` | 分页发生在 state/tag 过滤之后、heatmap 计算之前,本页才算重聚合 |
| 前端 | `@tanstack/react-virtual` 虚拟滚动 | 300+ 行只渲染视口 + overscan,避免一次性挂载上千 SVG |

热力图直接基于 `samples` 现算(`backend/app.py` 内联 SQL):取窗口内每桶的主导状态(BUSY > IDLE_R > OCCUPIED > FREE > UNREACH 优先级)。Timescale 的 chunk + index 撑得住,无须额外物化层。

## 6. 持久层:PostgreSQL + TimescaleDB

`PgRepo`(`backend/repo/repo.py`,asyncpg 连接池)是 `Repo` 协议的唯一实现。`samples` 是 Timescale **hypertable**,按 ts 1 天分块,90 天 retention policy 自动 drop 旧分块,7 天起 compression policy 自动压缩。其余表(`hosts` / `host_latest` / `state_changes` / `sessions` / `boots` / `settings`)是普通表。`tags` / `reasons_json` / `settings.value` 用 JSONB,`tags` 上有 GIN 索引(支持 `tags @> '["prod"]'` 毫秒级查询)。

**Repo 协议** 是后端无关的数据访问层(`backend/repo/__init__.py`),定义 `add_host` / `insert_sample` / `upsert_host_latest` / `record_state_change` / `upsert_session` / `prune_old_data` 等 async 方法。collector / scheduler / app / cli 都只依赖协议。

**DSN**:`DUT_PULSE_DSN=postgres://user:pass@host:5432/db`(`postgresql://` 同义)。`make_repo()` 拒绝任何其他 scheme。

```mermaid
flowchart LR
    subgraph App["backend.app:app"]
        Coll[collector]:::primary
        API[API routes]:::primary
        Sched[scheduler]:::primary
        Cli[backend.cli]:::primary
    end
    Repo[(Repo 协议)]:::success
    PG[("PostgreSQL +<br/>TimescaleDB")]:::success

    Coll --> Repo
    API --> Repo
    Sched --> Repo
    Cli --> Repo
    Repo == DUT_PULSE_DSN=postgres:// ==> PG

    classDef primary fill:#6C9BD2,stroke:#5B8AC1,color:#fff
    classDef success fill:#7EC699,stroke:#6DB588,color:#fff
```

## 7. 关键模块

| 文件 | 职责 |
|---|---|
| `backend/app.py` | **唯一入口**(PG-only):lifespan 起 `PgRepo` + scheduler;summary / hosts / heatmap / settings 路由内联 |
| `backend/scheduler.py` | tick → 入队 + 常驻 worker 池 + 优先队列 + 退避表 + daily prune |
| `backend/ssh_pool.py` | `SshConnectionPool`:按 (target, jump) 复用 asyncssh 连接,坏连接自动重建 |
| `backend/ssh_runner.py` | `SshExecutor` 协议;`AsyncSshExecutor`(默认 `pooled=True`)/ `FakeSshExecutor` |
| `backend/backoff.py` | `next_due_ts(consecutive_fail, last_ts, base, cap)` 纯函数:失联机指数退避 |
| `backend/parser.py` | 远端 stdout → `ParsedSample` 结构化字段 |
| `backend/state_engine.py` | 5 状态判定纯函数 |
| `backend/collector.py` | 串联 ssh→parse→decide→写库,供 scheduler 与 CLI 调用 |
| `backend/repo/__init__.py` | `Repo` 协议 + `make_repo(dsn)` 工厂 |
| `backend/repo/repo.py` | `PgRepo`:asyncpg 连接池 + 等价 SQL |
| `backend/repo/schema.sql` | PG schema + Timescale hypertable + retention/compression policy |
| `backend/cli.py` | 管理 CLI(add-host / list-hosts / dashboard / sample-now / prune;走 `Repo`) |
| `backend/settings_defaults.py` | 阈值默认值(`ssh_concurrency=64`) |
| `frontend/src/lib/states.ts` | 5 状态 UI 中文名 / 颜色权威源 |
| `frontend/src/components/HostTable.tsx` | 虚拟滚动表格(`@tanstack/react-virtual`) |
| `frontend/src/pages/` | 3 页:Dashboard / Host Detail / Settings |
| `scripts/pg.sh` | 在中控机起 / 维护 TimescaleDB 容器 |

API(全部挂 `/api`):`GET /api/summary`、`GET /api/facets`、`GET /api/hosts`(支持 `?window/?state/?category/?group/?tag/?q/?limit/?offset`)、`GET /api/hosts/{id}`、`POST /api/hosts/{id}/sample-now`、`GET|PATCH /api/settings`。前端三页:`/`、`/hosts/:id`、`/settings`。

## 8. DB Schema(主要表)

| 表 | 用途 | 关键字段 |
|---|---|---|
| `hosts` | 目标主机清单 | `id`, `hostname`, `ssh_target`, `jump_target`, `category`, `group_name`, `tags`(JSONB), `enabled` |
| `samples` | 时间序列采样(Timescale hypertable) | `host_id`, `ts`, `state`, `reachable`, `load_5m`, `nproc`, `load_ratio`, `disk_root_pct`, `mem_used_pct`, `active_users`, `error`, `reasons_json` |
| `host_latest` | **每台一行**最新采样投影(PK=host_id) | 与 samples 同字段子集;采样时 upsert,读路径主键查 |
| `state_changes` | 状态切换事件 | `host_id`, `ts`, `from_state`, `to_state`, `who` |
| `sessions` | 用户登录会话 | `host_id`, `user`, `from_ip`, `tty`, `login_ts`, `logout_ts` |
| `boots` | 重启事件 | `host_id`, `boot_ts` |
| `settings` | 可热加载阈值 | `key`, `value`(JSONB) |

`schema.sql` 整脚本幂等,`PgRepo.init()` 启动时无条件灌一次。

**保留 / 压缩**:`samples` 由 Timescale `add_retention_policy('samples', 90 days)` 自动整块 drop;7 天起 `add_compression_policy` 自动列式压缩。`raw_excerpt` 24h 清理由应用层 prune 处理(retention 是整行删除,粒度不够细)。

## 9. 部署拓扑

```
┌──────── 中心机 (Center, e.g. 192.0.2.5) ────────────────┐
│  systemd dut-pulse.service                               │
│    └─ uvicorn backend.app:app --port 28000               │
│        ├─ APScheduler (tick + daily prune)              │
│        ├─ asyncio worker 池 (并发 = ssh_concurrency)     │
│        ├─ SshConnectionPool (asyncssh 长连接复用)        │
│        └─ PgRepo → asyncpg pool → 127.0.0.1:5432         │
│                                                          │
│  Docker 容器 dut-pulse-pg (timescale/timescaledb:pg16):  │
│    └─ /data00/.../dut-pulse-pg-data (volume)             │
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
- TimescaleDB 容器(`scripts/pg.sh up`),DSN 注入 systemd `Environment=DUT_PULSE_DSN=postgres://...`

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

- `DUT_PULSE_DSN`(必填):`postgres://user:pass@host:5432/db` 或 `postgresql://...`;缺失时 `/health` 返回 503
- `DUT_PULSE_SCHED`(可选):`0` 跳过 scheduler 起 read-only(本地起读路径自测用)
- `DUT_PULSE_TEST_DSN`(测试):指向外部 PG;未设时 conftest 用 testcontainers 自动拉一个 timescaledb 容器

## 11. 测试

```bash
.venv/bin/pytest -v                          # 后端(testcontainers 自动起 timescaledb)
.venv/bin/pytest tests/test_state_engine.py  # 单文件(纯函数,不需 PG)
.venv/bin/pytest tests/repo/                 # Repo 协议
( cd frontend && npm test -- --run )         # 前端 vitest

DUT_PULSE_DSN=... bash scripts/smoke_api.sh        # 临时 uvicorn + 4 endpoint
DUT_PULSE_DSN=... bash scripts/smoke_frontend.sh   # 前端构建 + serve
bash scripts/smoke_full.sh                          # 中控机完整端到端验收
```

测试默认 `asyncio_mode="auto"`(pytest-asyncio),async 测试无需显式标记。SSH 用 `FakeSshExecutor` 注入。需要 PG 的测试通过 conftest 的 `pg_dsn` fixture 拿 DSN(testcontainers 自动起 timescaledb,session 级复用);docker / 镜像不可用时这些测试自动 skip,纯函数测试不受影响。
