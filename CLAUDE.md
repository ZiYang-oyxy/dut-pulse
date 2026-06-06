# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概述

DUT Pulse 是面向**共享 Linux 主机池**的实时占用监控工具(原型场景为芯片测试机 DUT,通用于任何"一组人共用一组 Linux 服务器"的场合)。中控机(FastAPI :28000)通过 APScheduler 定时 SSH 拉取每台目标主机的负载/会话/磁盘,经解析后用 5 状态判定纯函数定级,写入 SQLite(WAL,90 天保留),前端(Vite + React 18)展示热力条。完整设计见 `docs/architecture.md`,README.md 含状态语义详表。

## 常用命令

```bash
# 环境(Python 3.11+)
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'

# 后端 dev —— 用 backend.app:app,不起 scheduler、不连 SSH
.venv/bin/uvicorn backend.app:app --reload --port 28000
# 生产入口是 backend.main:app(注入 AsyncSshExecutor + scheduler),dev 勿用

# 前端 dev(http://localhost:5173,代理 /api → :28000)
cd frontend && npm install && npm run dev
cd frontend && npm run build    # tsc -b && vite build → frontend/dist

# 测试
.venv/bin/pytest -v                          # 全部后端
.venv/bin/pytest tests/test_state_engine.py  # 单文件
.venv/bin/pytest -k "heatmap"                # 按名筛选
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
```

## 架构关键路径

数据从 SSH 到前端经过严格分层,每层是可独立测试的纯函数/数据层:

```
scheduler.py  ──tick(interval)──▶ collector.sample_one
   │ 优先队列(Sample Now 走 enqueue_priority)        │
   │ daily prune cron                                 ▼
   │                              ssh_runner (SshExecutor 协议)
   │                                  │ AsyncSshExecutor=真机 / FakeSshExecutor=测试
   │                                  ▼
   │                              parser.py  远端 stdout → ParsedSample
   │                                  ▼
   │                              state_engine.decide_state  纯函数 → 5 状态
   │                                  ▼
   └─────────────────────────────▶ db.py  insert_sample / record_state_change / upsert_session
                                       ▼
                                  api/  →  frontend
```

- **`backend/app.py`** — `create_app(db_path, *, executor=None, static_dir=None)` 工厂。`executor=None` 时 lifespan **跳过 scheduler**(schema-only/只读测试用)。末尾挂 SPA catch-all(`frontend/dist/index.html` 存在才挂),catch-all 必须最后注册以免吞掉 API 路由。
- **`backend/ssh_runner.py`** — `SshExecutor` 是协议;生产用 `AsyncSshExecutor`,测试注入 `FakeSshExecutor`。**测试 SSH 行为不要连真机**,用 fake。
- **`backend/state_engine.py`** — `decide_state(...)` 是无副作用纯函数,5 状态判定逻辑全在此。改状态语义只动这里 + 对应测试。BUSY 的 load 触发是双段公式:`max(load_busy_min, load_busy_thr × nproc)`。状态 UI 中文名/颜色权威源在 `frontend/src/lib/states.ts` 的 `STATE_INFO`(BUSY=占用/红、OCCUPIED=在用/橙、IDLE_R=空跑/蓝、FREE=空闲/绿、UNREACH=失联/灰、STALE=沉寂/虚线);README 与此一致。
- **`backend/collector.py`** — `sample_one` / `sample_many`,串起 ssh→parse→decide→写库。
- **`backend/db.py`** — SQLite 数据层。schema 在 `schema.sql`,迁移靠 `PRAGMA user_version`(只前进、无回滚)。`:memory:` 不启用 WAL(测试用)。
- **`backend/settings_defaults.py`** — 阈值默认值。`load_busy_thr` / `load_busy_min` / `active_idle_min` / `stale_days` 可在设置页热加载调整;`user_proc_cpu_pct` / `user_proc_rss_mib` 需直改 DB。

API(全部挂 `/api`):`GET /api/summary`、`GET /api/hosts`、`GET /api/hosts/{id}`、`POST /api/hosts/{id}/sample-now`、`GET|PATCH /api/settings`。前端三页:`/`、`/hosts/:id`、`/settings`。

## 约定与注意事项

- **dev vs prod 入口必须分清**:`backend.app:app`(dev,无 scheduler/SSH)≠ `backend.main:app`(prod)。
- 测试默认 `asyncio_mode = "auto"`(pytest-asyncio),async 测试无需显式标记。
- DB 路径由环境变量 `DUT_PULSE_DB` 统一控制,默认 `/var/lib/dut-pulse/db.sqlite`(对齐中心机生产路径)。本地 dev 需显式 `export DUT_PULSE_DB=./dutpulse.db` 指向可写路径。
- 部署:`scripts/install.sh`(首次)/ `upgrade.sh` / `uninstall.sh`,systemd unit 在 `deploy/dut-pulse.service`。DUT 免密钥配置见 `scripts/setup_dut_keys.sh`。
- 本机推送中控机迭代:`scripts/remote.sh sync-be`(只改后端,跳前端构建 + smoke)/ `sync-fe`(只改前端,跳 pip)/ `sync`(完整 + smoke)。底层走 `SCOPE=backend|frontend|full scripts/upgrade.sh`。
- 全局指令要求:所有总结用**中文**;文档图表用 **Mermaid** 并先过 `mermaid-sop-check` 校验。
