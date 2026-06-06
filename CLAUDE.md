# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概述

DUT Pulse 是面向**共享 Linux 主机池**的实时占用监控工具(原型场景为芯片测试机 DUT,通用于任何"一组人共用一组 Linux 服务器"的场合)。中控机(FastAPI :28000)用 APScheduler 触发 tick → 入队 → 常驻 worker 池并发 SSH 拉取(`SshConnectionPool` 复用长连接),经解析后用 5 状态判定纯函数定级,通过 `Repo` 协议写入 **PostgreSQL + TimescaleDB**(生产)或 SQLite(dev/回滚锚),前端(Vite + React 18 + 虚拟滚动)展示热力条。完整设计见 `docs/architecture.md`,README.md 含状态语义详表。

## 常用命令

```bash
# 环境(Python 3.11+)
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'

# 后端 dev —— SQLite 路径,backend.app:app,不起 scheduler、不连 SSH
.venv/bin/uvicorn backend.app:app --reload --port 28000
# 生产入口是 backend.app_pg:app(PG-only,需 DUT_PULSE_DSN);
# backend.main:app 是历史 SQLite 兼容入口(走 backend.app + AsyncSshExecutor)。

# 前端 dev(http://localhost:5173,代理 /api → :28000)
cd frontend && npm install && npm run dev
cd frontend && npm run build    # tsc -b && vite build → frontend/dist

# 测试
.venv/bin/pytest -v                          # 全部后端
.venv/bin/pytest tests/test_state_engine.py  # 单文件
.venv/bin/pytest -k "heatmap"                # 按名筛选
.venv/bin/pytest tests/repo/                 # Repo 协议(SQLite 默认;设 DUT_PULSE_TEST_DSN=postgres://... 时同样跑 PG)
( cd frontend && npm test -- --run )         # 前端(vitest)

# Lint(ruff;line-length=100,E501 已忽略)
.venv/bin/ruff check backend tests
.venv/bin/ruff format backend tests

# e2e 冒烟
bash scripts/smoke_api.sh        # 临时 uvicorn + 5 endpoint
bash scripts/smoke_frontend.sh
bash scripts/smoke_full.sh       # 完整冒烟验收

# CLI(管理主机/配置;直连 DB)
.venv/bin/python -m backend.cli add-host root@<ip> --hostname <h> --category <c> --group <g> --tag a --tag b
.venv/bin/python -m backend.cli edit-host <id|ssh_target> --category <c> --group <g>
.venv/bin/python -m backend.cli list-hosts
.venv/bin/python -m backend.cli sample-now --host <id>

# PG 部署 / 维护(中控机)
bash scripts/remote_pg.sh up                   # docker run timescaledb 容器
bash scripts/remote_pg.sh apply-schema         # 灌入 backend/repo/pg_schema.sql(幂等)
bash scripts/remote_pg.sh verify               # hypertable + 策略 + 写入回读
python -m scripts.migrate_sqlite_to_pg \
    --src sqlite:///./dutpulse.db \
    --dst postgres://dutpulse:pass@127.0.0.1:5432/dutpulse   # 一次性历史回填(幂等)
```

## 架构关键路径

数据从 SSH 到前端经过严格分层,每层是可独立测试的纯函数 / 数据层。Phase 1–3 落地后,collector / API / scheduler 都只依赖 `Repo` 协议,持久层由 `DUT_PULSE_DSN` 选 PG 或 SQLite。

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
                 collector.sample_one        commit=False,sample_many 在批量边界一次 commit
                       │ ssh_runner → parser → state_engine.decide_state
                       ▼
                 Repo (PgRepo | SqliteRepo)  insert_sample / upsert_host_latest /
                       │                       record_state_change / upsert_session/boot
                       ▼
                 PG (Timescale hypertable)   保留/压缩由 add_retention_policy / add_compression_policy
                  或 SQLite(WAL,90d prune)
                       │
                       ▼
                 backend.app_pg / backend.api/* → frontend(虚拟滚动 + 分页)
```

- **`backend/app_pg.py`** — **生产入口**(PG-only):lifespan 起 `PgRepo` + scheduler;summary / hosts / heatmap / settings 路由直接写在该文件里(为快速切换 PG,未走 `backend/api/*.py`)。
- **`backend/app.py`** — 历史 SQLite 工厂:`create_app(db_path, *, executor=None, static_dir=None)`,`executor=None` 时 lifespan 跳过 scheduler(schema-only/测试用)。SPA catch-all 必须最后注册以免吞掉 API 路由。
- **`backend/repo/`** — `Repo` 协议(`__init__.py`)+ `SqliteRepo`(包装 `db.py`)+ `PgRepo`(asyncpg 连接池);`make_repo(dsn)` 工厂按 scheme 选实现。`pg_schema.sql` 含 Timescale hypertable + retention/compression policy。
- **`backend/scheduler.py`** — tick 仅入队不阻塞;常驻 `_worker` 协程从 priority/normal 双队列取 host,并发上限 = `ssh_concurrency`。失联机用 `backend.backoff.next_due_ts` 指数退避(base × 2^k,封顶 1800s),恢复后立即清零。注册 heatmap rollup(每 10 分钟)与 daily prune。
- **`backend/ssh_pool.py`** — `SshConnectionPool` 按 `(target, jump_target)` 复用 asyncssh 连接,坏连接(`ConnectionError`)自动 drop + 下次重建;每 key 一把 `asyncio.Lock` 防并发首建多条连接。
- **`backend/ssh_runner.py`** — `SshExecutor` 是协议;生产 `AsyncSshExecutor(pooled=True)` 默认走 `SshConnectionPool`;测试注入 `FakeSshExecutor`。**测试 SSH 行为不要连真机**,用 fake。
- **`backend/state_engine.py`** — `decide_state(...)` 是无副作用纯函数,5 状态判定逻辑全在此。改状态语义只动这里 + 对应测试。BUSY 的 load 触发是双段公式:`max(load_busy_min, load_busy_thr × nproc)`。状态 UI 中文名 / 颜色权威源在 `frontend/src/lib/states.ts` 的 `STATE_INFO`(BUSY=占用/红、OCCUPIED=在用/橙、IDLE_R=空跑/蓝、FREE=空闲/绿、UNREACH=失联/灰、STALE=沉寂/虚线);README 与此一致。
- **`backend/collector.py`** — `sample_one` / `sample_many`,串起 ssh→parse→decide→写库;`commit` 形参在批量路径(`sample_many`)关闭单行提交,所有 host 写完后一次 `commit()`(每 tick 数千次 fsync → 1 次)。fatal 兜底分支单独 commit。
- **`backend/db.py`** — SQLite 数据层。schema 在 `schema.sql`,迁移靠 `PRAGMA user_version`(只前进、无回滚;v6 加 `host_latest`、v7 加 `heatmap_buckets`)。`:memory:` 不启用 WAL(测试用)。
- **`backend/settings_defaults.py`** — 阈值默认值。`load_busy_thr` / `load_busy_min` / `active_idle_min` / `stale_days` / `ssh_concurrency`(默 64)可在设置页热加载调整;`user_proc_cpu_pct` / `user_proc_rss_mib` 需直改 DB。

API(全部挂 `/api`,PG 路径在 `app_pg.py`,SQLite 路径在 `backend/api/*.py`):`GET /api/summary`、`GET /api/facets`、`GET /api/hosts`(支持 `?window/?state/?category/?group/?tag/?q/?limit/?offset`,响应含 `total`)、`GET /api/hosts/{id}`、`POST /api/hosts/{id}/sample-now`、`GET|PATCH /api/settings`。前端三页:`/`、`/hosts/:id`、`/settings`,首页表格用 `@tanstack/react-virtual` 虚拟滚动。

## 约定与注意事项

- **入口分清**:
  - `backend.app_pg:app` — **生产**(PG-only,systemd unit 跑这个,需 `DUT_PULSE_DSN`)
  - `backend.app:app` — **dev / 测试**(SQLite,无 scheduler/SSH)
  - `backend.main:app` — 历史 SQLite 兼容入口(`AsyncSshExecutor` + scheduler);新代码走 PG 路径优先。
- **新加 DB 操作走 `Repo` 协议**,不要让上层(collector/api/scheduler)直接 `import backend.db`;两后端要同时实现并跑 `tests/repo/` 同套断言。
- **PG 路径的 API 改动**:`backend/app_pg.py` 内联了 summary/hosts/detail/heatmap 的 SQL,改契约时**两边**(`backend/api/*.py` SQLite 路径 + `app_pg.py` PG 路径)需同步;前端契约对齐以 PG 路径为准。
- 测试默认 `asyncio_mode = "auto"`(pytest-asyncio),async 测试无需显式标记。
- DB 路径 / DSN:
  - 生产:systemd `Environment=DUT_PULSE_DSN=postgres://...`(由 `deploy/dut-pulse.service` 占位渲染)
  - dev SQLite:`DUT_PULSE_DB` 默认 `/var/lib/dut-pulse/db.sqlite`,本地需 `export DUT_PULSE_DB=./dutpulse.db`
  - 未设 `DUT_PULSE_DSN` 时上层自动回退 `sqlite:///$DUT_PULSE_DB`,作为回滚锚。
- 部署:`scripts/install.sh`(首次)/ `upgrade.sh` / `uninstall.sh`,systemd unit 在 `deploy/dut-pulse.service`(跑 `backend.app_pg:app`)。PG 容器维护用 `scripts/remote_pg.sh`;一次性 SQLite→PG 回填用 `scripts/migrate_sqlite_to_pg.py`(幂等)。
- **回滚预案**:中控机 `/var/lib/dut-pulse/db.sqlite` 保留作为锚;PG 异常时把 systemd `DUT_PULSE_DSN` 切回 `sqlite:///...` 即回退,无需改代码。
- 本机推送中控机迭代:`scripts/remote.sh sync-be`(只改后端,跳前端构建 + smoke)/ `sync-fe`(只改前端,跳 pip)/ `sync`(完整 + smoke)。底层走 `SCOPE=backend|frontend|full scripts/upgrade.sh`。
- 全局指令要求:所有总结用**中文**;文档图表用 **Mermaid** 并先过 `mermaid-sop-check` 校验。
