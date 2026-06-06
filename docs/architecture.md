# Architecture

> 本文档面向开源社区,概述 DUT Pulse 的整体架构、数据流与状态判定。
> 安装步骤见 README;深度调参见各模块源码注释。

## 1. 概述

DUT Pulse 由一个**中心机**(Center)定时 SSH 拉取 N 台**目标主机**(Hosts)的负载、会话、磁盘等指标,在中心机本地完成解析与状态判定,写入 SQLite 时间序列,并通过 FastAPI + 静态前端提供仪表盘。

设计哲学:

- **零侵入**:目标主机只需 SSH 可达 + 一条普通用户 shell;无需安装 agent。
- **纯函数判定**:5 状态决策是无副作用纯函数(`backend/state_engine.py`),易测试、易调试。
- **写入即定级**:采样后立刻判定状态并落库,前端只读;读路径不经过 collector。
- **单点有状态**:中心机是唯一的有状态节点,目标主机端可被任意替换。

## 2. 架构总览

中心机内含调度器、API、SQLite 与前端静态产物四件一体;浏览器只与中心机通信,不直连目标主机。

```mermaid
flowchart TB
    subgraph Central["中心机 (FastAPI :28000)"]
        direction TB
        APS["APScheduler<br/>tick + prune"]:::primary
        API["FastAPI 路由<br/>/api/*"]:::primary
        SPA["前端静态产物<br/>frontend/dist"]:::primary
        DB[("SQLite<br/>WAL · 90d")]:::success
        APS --> DB
        API --> DB
        SPA -.挂载.-> API
    end

    Browser(["浏览器"]):::grey
    H1[/"Host 1"/]:::warning
    H2[/"Host 2"/]:::warning
    HN[/"Host N"/]:::warning

    Browser ==HTTP==> API
    APS ==SSH==> H1
    APS ==SSH==> H2
    APS ==SSH==> HN

    classDef primary fill:#6C9BD2,stroke:#5B8AC1,color:#fff
    classDef success fill:#7EC699,stroke:#6DB588,color:#fff
    classDef warning fill:#F0C27A,stroke:#DFB169,color:#fff
    classDef grey    fill:#B0B5BD,stroke:#9FA4AC,color:#fff
```

调度器以固定间隔向所有启用的 Host 并发发起一条聚合 SSH 命令(单次包含 `uptime` / `who` / `w` / `df` / `free` / `ps` / `tmux` 等),拉回 stdout 后在中心机本地完成解析与状态判定。

## 3. 数据流

后端按 "采集 → 解析 → 判定 → 持久化 → 暴露" 五层组织,每层依赖只指向下层,均可独立测试。

| 层 | 文件 | 输入 | 输出 |
|---|---|---|---|
| 调度 | `backend/scheduler.py` | tick / 优先队列 | 触发 sample_one |
| SSH 执行 | `backend/ssh_runner.py` | 命令字符串 | 远端 stdout (RunResult) |
| 解析 | `backend/parser.py` | 远端 stdout | `ParsedSample` |
| 状态判定 | `backend/state_engine.py` | ParsedSample + cfg | `StateDecision` |
| 编排 | `backend/collector.py` | host + cfg | 调四层并写库 |
| 持久化 | `backend/db.py` | Sample / State / Session | SQLite 写入 |
| API | `backend/api/*.py` | HTTP 请求 | JSON 响应 |
| UI | `frontend/src/` | API 数据 | 浏览器渲染 |

`SshExecutor` 是协议(Protocol):生产用 `AsyncSshExecutor`(asyncssh),测试注入 `FakeSshExecutor`,因此整条链路都可以在不连真机的情况下端到端测试。`collector` 是唯一的副作用枢纽,串联 SSH → 解析 → 判定 → 写库,并兜底所有异常(永不抛出)。

周期 tick 与 Sample Now 走同一条 collector 路径,差别仅在触发源:tick 经 APScheduler 批量并发;Sample Now 经 `asyncio.Queue` 单点入队。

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

## 5. 关键模块

| 文件 | 职责 |
|---|---|
| `backend/app.py` | FastAPI 应用工厂(dev 入口,`executor=None` 时跳过 scheduler) |
| `backend/main.py` | 生产入口(注入 `AsyncSshExecutor` + scheduler) |
| `backend/scheduler.py` | APScheduler tick + 优先队列(Sample Now)+ daily prune |
| `backend/ssh_runner.py` | `SshExecutor` 协议;`AsyncSshExecutor` / `FakeSshExecutor` |
| `backend/parser.py` | 远端 stdout → `ParsedSample` 结构化字段 |
| `backend/state_engine.py` | 5 状态判定纯函数 |
| `backend/collector.py` | 串联 ssh→parse→decide→写库,供 scheduler 与 CLI 调用 |
| `backend/db.py` | SQLite 数据层(WAL + `PRAGMA user_version` 迁移) |
| `backend/api/*.py` | summary / hosts / hosts/:id / sample-now / settings |
| `backend/cli.py` | 管理 CLI(add-host / list-hosts / sample-now) |
| `backend/settings_defaults.py` | 阈值默认值 |
| `frontend/src/lib/states.ts` | 5 状态 UI 中文名 / 颜色权威源 |
| `frontend/src/pages/` | 3 页:Dashboard / Host Detail / Settings |

## 6. DB Schema

主要表(完整见 `backend/schema.sql`):

| 表 | 用途 | 关键字段 |
|---|---|---|
| `hosts` | 目标主机清单 | `id`, `hostname`, `ssh_target`, `jump_target`, `category`, `group_name`, `tags`, `enabled` |
| `samples` | 时间序列采样 | `host_id`, `ts`, `state`, `reachable`, `load_5m`, `nproc`, `load_ratio`, `disk_root_pct`, `active_users`, `error`, `reasons_json` |
| `state_changes` | 状态切换事件 | `host_id`, `ts`, `from_state`, `to_state`, `who` |
| `sessions` | 用户登录会话 | `host_id`, `user`, `from_ip`, `tty`, `login_ts`, `logout_ts` |
| `settings` | 可热加载阈值 | `key`, `value` (JSON) |

迁移策略:`PRAGMA user_version` 单调递增,只前进、无回滚。`schema.sql` 是从空库起的初始 schema;之后的迁移在 `backend/db.py` 的 `migrate()` 函数里。90 天保留:每日 cron `DELETE FROM samples WHERE ts < (now - 90d)`。

## 7. 部署拓扑

```
┌──────── 中心机 (Center, e.g. 192.0.2.5) ─────────┐
│  systemd dut-pulse.service                        │
│    └─ uvicorn backend.main:app --port 28000       │
│        ├─ APScheduler (默 30s tick)               │
│        ├─ AsyncSshExecutor (asyncssh)             │
│        └─ SQLite at /var/lib/dut-pulse/db.sqlite  │
│  Web UI: http://<center-host>:28000               │
└────┬──────────────────────────────────────────────┘
     │ ssh admin@<host>     (可选 ProxyJump)
     ├─→ Host host-01 (192.0.2.10)
     ├─→ Host host-02 (192.0.2.11)
     └─→ ... 任意数量
```

中心机要求:

- Debian 12 / Ubuntu 22.04+,有 `python3 / npm / git / curl / systemd`
- 部署用户(由环境变量 `DUT_USER` 指定,例如 `admin`)对每台目标主机有 `ssh <user>@<host>` 免密(`scripts/setup_dut_keys.sh`)

目标主机要求:

- SSH 可达
- 一条普通用户 shell(无需 sudo,只要能跑 `ps` / `uptime` / `df`)

跳板机场景(部分目标主机不可直连):用 asyncssh 原生 ProxyJump,详见 README "跳板机场景" 段。

## 8. 配置项

阈值(`backend/settings_defaults.py`)分两类:

**可热加载**(Settings 页改,即时生效;经 `PATCH /api/settings`,scheduler 下次 tick 即生效):

- `load_busy_thr`(默 0.1):BUSY 的 load 比例触发线
- `load_busy_min`(默 4):BUSY 的 load 绝对下限
- `active_idle_min`(默 600 秒):活跃用户的空闲阈值
- `stale_days`(默 7):STALE 触发天数

**需直改 DB**(本来就少改,设计上不暴露 UI):

- `user_proc_cpu_pct`(默 10):detached 用户进程升 BUSY 的 CPU 阈值
- `user_proc_rss_mib`(默 1024):同上,RSS 阈值

DB 路径由环境变量 `DUT_PULSE_DB` 控制,默认 `/var/lib/dut-pulse/db.sqlite`;dev 显式指向可写路径(如 `./dutpulse.db`)。

## 9. 测试

```bash
.venv/bin/pytest -v                          # 后端单元 + 集成
.venv/bin/pytest tests/test_state_engine.py  # 单文件
( cd frontend && npm test -- --run )         # 前端 vitest

bash scripts/smoke_api.sh        # 临时 uvicorn + 5 endpoint
bash scripts/smoke_frontend.sh   # 前端构建 + serve
bash scripts/smoke_full.sh       # 完整端到端验收
```

测试默认 `asyncio_mode="auto"`(pytest-asyncio),async 测试无需显式标记。SSH 用 `FakeSshExecutor` 注入,数据库用 `:memory:`(不启用 WAL)。`backend.app:create_app(executor=None)` 模式跳过 scheduler / SSH,适合纯 schema / 只读测试。
