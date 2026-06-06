# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概述

DUT Pulse 是面向**共享 Linux 主机池**的实时占用监控工具(原型场景为芯片测试机 DUT,通用于任何"一组人共用一组 Linux 服务器"的场合)。中控机(FastAPI :28000)用 APScheduler 触发 tick → 入队 → 常驻 worker 池并发 SSH 拉取(`SshConnectionPool` 复用长连接),经解析后用 6 状态判定纯函数定级,通过 `Repo` 协议写入 **PostgreSQL + TimescaleDB**,前端(Vite + React 18 + 虚拟滚动)展示热力条。完整设计见 `docs/architecture.md`,README.md 含状态语义详表。

> **持久层是 PG-only**(asyncpg + TimescaleDB)。SQLite 实现已彻底移除;`DUT_PULSE_DSN` 必须是 `postgres://...`。

## 常用命令

```bash
# 环境(Python 3.11+)
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'

# 后端 dev —— 需 DUT_PULSE_DSN 指向一个可写的 PG (TimescaleDB)
export DUT_PULSE_DSN=postgres://dutpulse:dutpulse@127.0.0.1:5432/dutpulse
DUT_PULSE_SCHED=0 .venv/bin/uvicorn backend.app:app --reload --port 28000

# 前端 dev(http://localhost:5173,代理 /api → :28000)
cd frontend && npm install && npm run dev
cd frontend && npm run build    # tsc -b && vite build → frontend/dist

# 测试(testcontainers 自动拉 timescale/timescaledb 容器,需要本机 docker)
.venv/bin/pytest -v                          # 全部后端
.venv/bin/pytest tests/test_state_engine.py  # 单文件
.venv/bin/pytest tests/repo/                 # Repo 协议
( cd frontend && npm test -- --run )         # 前端(vitest)
# 已经有外部 PG 时可跳过容器:export DUT_PULSE_TEST_DSN=postgres://...

# Lint(ruff;line-length=100,E501 已忽略)
.venv/bin/ruff check backend tests
.venv/bin/ruff format backend tests

# e2e 冒烟(需 DUT_PULSE_DSN)
DUT_PULSE_DSN=... bash scripts/smoke_api.sh
DUT_PULSE_DSN=... bash scripts/smoke_frontend.sh
bash scripts/smoke_full.sh                   # 中控机完整冒烟验收

# CLI(管理主机/配置;直连 PG,默认读 $DUT_PULSE_DSN)
.venv/bin/python -m backend.cli add-host root@<ip> --hostname <h> --category <c> --group <g> --tag a --tag b
.venv/bin/python -m backend.cli edit-host <id|ssh_target> --category <c> --group <g>
.venv/bin/python -m backend.cli list-hosts
.venv/bin/python -m backend.cli sample-now <id|ssh_target>

# PG 部署 / 维护(中控机)
bash scripts/pg.sh up                   # docker run timescaledb 容器
bash scripts/pg.sh apply-schema         # 灌入 backend/repo/schema.sql(幂等)
bash scripts/pg.sh verify               # hypertable + 策略 + 写入回读
```

## 架构关键路径

数据从 SSH 到前端经过严格分层,每层是可独立测试的纯函数 / 数据层。collector / API / scheduler 都只依赖 `Repo` 协议,持久层是 PostgreSQL + TimescaleDB。

```
APScheduler tick ──▶ 入队 normal_q          (Sample Now 走 priority_q)
                       │
                       ▼
                 worker × N (asyncio)        ssh_concurrency 默认 64,失联机指数退避(backend/backoff.py)
                       │
                       ▼
                 SshConnectionPool           per-(target, jump) 复用 asyncssh 长连接
                       │
                       ▼
                 collector.sample_one        ssh → parse → decide → 写 Repo
                       │ ssh_runner → parser → state_engine.decide_state
                       ▼
                 Repo (PgRepo)               insert_sample / upsert_host_latest /
                       │                       record_state_change / upsert_session/boot
                       ▼
                 PG (Timescale hypertable)   保留/压缩由 add_retention_policy / add_compression_policy
                       │
                       ▼
                 backend.app:app → frontend(虚拟滚动 + 分页)
```

- **`backend/app.py`** — **唯一入口**(PG-only):lifespan 起 `PgRepo` + scheduler;summary / hosts / heatmap / settings 路由直接写在该文件里(SQL 内联,不拆 router)。SPA catch-all 必须最后注册以免吞掉 API 路由。模块级实例 `app = create_app(_DSN)`;`DUT_PULSE_DSN` 缺失时占位 app 的 `/health` 返回 503。
- **`backend/repo/`** — `Repo` 协议(`__init__.py`)+ `PgRepo`(`repo.py`,asyncpg 连接池);`make_repo(dsn)` 工厂只接受 `postgres://` / `postgresql://` scheme。`schema.sql` 含 Timescale hypertable + retention/compression policy。
- **`backend/scheduler.py`** — tick 仅入队不阻塞;常驻 `_worker` 协程从 priority/normal 双队列取 host,并发上限 = `ssh_concurrency`。失联机用 `backend.backoff.next_due_ts` 指数退避(base × 2^k,封顶 1800s),恢复后立即清零。注册 daily prune;heatmap rollup 不再需要(PG 路径直接现算)。
- **`backend/ssh_pool.py`** — `SshConnectionPool` 按 `(target, jump_target)` 复用 asyncssh 连接,坏连接(`ConnectionError`)自动 drop + 下次重建;每 key 一把 `asyncio.Lock` 防并发首建多条连接。
- **`backend/ssh_runner.py`** — `SshExecutor` 是协议;生产 `AsyncSshExecutor(pooled=True)` 默认走 `SshConnectionPool`;测试注入 `FakeSshExecutor`。**测试 SSH 行为不要连真机**,用 fake。
- **`backend/state_engine.py`** — `decide_state(...)` 是无副作用纯函数,6 状态判定逻辑全在此。改状态语义只动这里 + 对应测试。BUSY 的 load 触发是双段公式:`max(load_busy_min, load_busy_thr × nproc)`。状态 UI 中文名 / 颜色权威源在 `frontend/src/lib/states.ts` 的 `STATE_INFO`(BUSY=占用/红、OCCUPIED=在用/橙、IDLE_R=空跑/蓝、FREE=空闲/绿、UNREACH=失联/灰、AUTHFAIL=鉴权失败/紫、STALE=沉寂/虚线);README 与此一致。
- **`backend/collector.py`** — `sample_one` / `sample_many`,串起 ssh→parse→decide→写库;Repo 内部自动 commit,sample_many 用 semaphore 控制并发。fatal 兜底仍写一条 `state=UNREACH` 的 sample。
- **`backend/settings_defaults.py`** — 阈值默认值。`load_busy_thr` / `load_busy_min` / `active_idle_min` / `stale_days` / `ssh_concurrency`(默 64)可在设置页热加载调整;`user_proc_cpu_pct` / `user_proc_rss_mib` 需直改 DB。

API(全部挂 `/api`,逻辑都在 `backend/app.py` 内联):`GET /api/summary`、`GET /api/facets`、`GET /api/hosts`(支持 `?window/?state/?category/?group/?tag/?q/?limit/?offset`,响应含 `total`)、`GET /api/hosts/{id}`、`POST /api/hosts/{id}/sample-now`、`GET|PATCH /api/settings`。前端三页:`/`、`/hosts/:id`、`/settings`,首页表格用 `@tanstack/react-virtual` 虚拟滚动。

## 约定与注意事项

- **唯一入口**:`backend.app:app`(systemd unit 跑这个,需 `DUT_PULSE_DSN=postgres://...`)。
- **新加 DB 操作走 `Repo` 协议**,不要让上层(collector / app / scheduler / cli)直接写 SQL 散在各处。新方法补在 `Repo` 协议 + `PgRepo` 实现 + `tests/repo/test_repo.py`。
- 测试默认 `asyncio_mode = "auto"`(pytest-asyncio),async 测试无需显式标记。需要 PG 的测试通过 conftest 的 `pg_dsn` fixture 拿 DSN(testcontainers 自动拉容器,或 `DUT_PULSE_TEST_DSN` 直连外部 PG);docker / 镜像不可用时这些测试自动 skip,纯函数测试不受影响。
- **DSN**:生产由 systemd `Environment=DUT_PULSE_DSN=postgres://...`(由 `deploy/dut-pulse.service` 占位渲染,渲染时从 `.env.remote` 的 `PG_*` 变量拼出)。
- 部署:`scripts/install.sh`(首次)/ `upgrade.sh` / `uninstall.sh`,systemd unit 在 `deploy/dut-pulse.service`(跑 `backend.app:app`)。PG 容器维护用 `scripts/pg.sh`(`up`/`down`/`apply-schema`/`verify`/`psql`/`purge`)。
- 本机推送中控机迭代:`scripts/remote.sh sync-be`(只改后端,跳前端构建 + smoke)/ `sync-fe`(只改前端,跳 pip)/ `sync`(完整 + smoke)。底层走 `SCOPE=backend|frontend|full scripts/upgrade.sh`。
- 全局指令要求:所有总结用**中文**;文档图表用 **Mermaid** 并先过 `mermaid-sop-check` 校验。
