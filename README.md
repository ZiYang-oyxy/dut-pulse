# DUT Pulse

> Real-time occupancy monitor for shared Linux hosts.

DUT Pulse 是一个面向**共享 Linux 主机池**的实时占用监控工具:从一台中控机出发,worker 池并发 SSH 拉取每台目标机器的负载/会话/磁盘(连接复用、失联机指数退避),经 6 状态规则定级,写入 PostgreSQL + TimescaleDB,通过 Web UI 展示热力条。最初为芯片测试机(DUT,Device Under Test)场景开发,但适用于任何"一组人共用一组 Linux 服务器,需要看谁在用、什么时候空闲"的场合 —— FPGA 实验室、AI 训练机房、性能测试机池、CI runner 集群等。

**Highlights**:
- 被监控机器**零安装**(只需 SSH 可达 + 一条普通用户 shell)
- 6 状态语义:占用 / 在用 / 空跑 / 空闲 / 失联 / 鉴权失败,见下方对照表
- **500+ 台规模可用**:asyncssh 连接池复用 + worker 池(默认 64 并发)+ 失联机指数退避
- 持久层:PostgreSQL + TimescaleDB(`samples` hypertable + 自动保留/压缩);通过 `Repo` 协议封装,易于将来扩展其他后端
- 读路径优化:`host_latest` 投影表(O(主机数) 主键查)+ API 分页 + 前端虚拟滚动
- FastAPI + Vite + React 18,单文件 systemd 服务,Debian/Ubuntu 一键部署

详细架构见 `docs/architecture.md`。

```
浏览器 ──HTTP──▶ 中控机 (FastAPI :28000) ──SSH(连接池复用)──▶ 目标主机 × N
                       │                                          ▲
                       │  APScheduler tick → 入队 → worker 池 ────┘
                       │
                       └─ PostgreSQL + TimescaleDB(samples hypertable, 90d 自动保留)
```

## Quick start

前置:中控机一台(Debian 12 / Ubuntu 22.04+,已装 `python3 / npm / git / curl / systemd / docker`),目标机器 SSH 可达且配置好免密(见 `scripts/setup_dut_keys.sh`)。持久层用本地 TimescaleDB 容器。

```bash
# 1) 在中控机克隆
git clone https://github.com/ZiYang-oyxy/dut-pulse.git
cd dut-pulse

# 2) 起 TimescaleDB 容器(中控机本地)
cp .env.remote.example .env.remote && $EDITOR .env.remote   # 设密码 / PG_DATA_DIR / SSH 信息
bash scripts/pg.sh up                # docker run timescale/timescaledb:latest-pg16
bash scripts/pg.sh apply-schema      # 灌入 backend/repo/schema.sql(幂等)
bash scripts/pg.sh verify            # hypertable + retention/compression 策略 + 写入回读

# 3) 首次安装(显式指定服务运行账户;DSN 注入 systemd unit)
export DUT_USER=$(whoami)
export DUT_PULSE_DSN='postgres://dutpulse:<password>@127.0.0.1:5432/dutpulse'
sudo -E bash scripts/install.sh

# 4) 加几台目标机器(CLI 默认读 $DUT_PULSE_DSN)
.venv/bin/python -m backend.cli add-host root@192.0.2.10 \
    --hostname host-01 --category lab --group pool-a
.venv/bin/python -m backend.cli list-hosts

# 5) 浏览器打开 http://<center-host>:28000
```

如果你在本机开发、想推送到中控机迭代,见下面 "## 从本机一键推送" 段。

## 状态语义

| 状态 | UI 名 | 颜色 | 含义 |
|---|---|---|---|
| BUSY     | 占用 | 红 | 有人在用 + load 高(load_5m ≥ max(load_busy_min, load_busy_thr × nproc));"有人在用" = SSH 活跃 / pts 前台跑命令 / detached 用户进程超阈值 / tmux 会话内有用户进程,任一 |
| OCCUPIED | 在用 | 橙 | 有人在用 + load 不高 |
| IDLE_R   | 空跑 | 蓝 | 在线 + load 高 + 没识别到用户活动(疑似系统任务,如 cron / apt 索引) |
| FREE     | 空闲 | 绿 | 无活动 + load 低 |
| UNREACH  | 失联 | 灰 | SSH 失败 / 超时 / 完全无信号 |
| AUTHFAIL | 鉴权失败 | 紫 | SSH 通但登录被拒(密钥/账号问题,与网络失联区分) |
| STALE    | 沉寂 | 虚线 | 距上次登录 > stale_days(叠加 flag,非独立状态) |

> UI 中文名以 `frontend/src/lib/states.ts` 的 `STATE_INFO`(及主页"状态说明"弹层)为权威。
> 注意:BUSY 的 UI 文案是"占用"而非"在用"——"在用"对应 OCCUPIED(中负载场景)。

"有人在用"靠**进程谱系**判定:祖先链含 sshd(且子树有 pts)/ tmux / screen / dtach 或控制终端是 pts → 用户态进程。本工具不识别"谁",只判断"机器在不在被使用"。

BUSY 的 load 触发是双段公式:小核机看绝对下限 `load_busy_min`(默 4),大核机看比例 `load_busy_thr × nproc`(默 0.1 × nproc),取较大者。例如 8 核机 load_5m≥4 触发,192 核机 load_5m≥19.2 触发。

阈值 `load_busy_thr` / `load_busy_min` / `active_idle_min` / `stale_days` 在设置页可调,热加载。
`user_proc_cpu_pct`(默 10) / `user_proc_rss_mib`(默 1024)定义 detached 用户进程升 BUSY 的阈值,在 `backend/settings_defaults.py`,需直改 DB 调整。

## 仓库布局

```
backend/
  app.py                    生产入口(PG-only,systemd unit 跑这个)
  repo/                     Repo 协议 + PgRepo + schema.sql
  ssh_pool.py               asyncssh 连接池(per-target 复用)
  ssh_runner.py             SshExecutor 协议 / Async / Fake
  scheduler.py              tick → 入队 + worker 池 + 优先队列 + 退避 + prune
  backoff.py                失联机指数退避纯函数
  collector.py              单台/批量采集
  parser.py                 远端 stdout → 结构化字段
  state_engine.py           6 状态判定纯函数
  cli.py                    管理 CLI(主机 / 配置 / dashboard / sample-now / prune)
frontend/                   Vite + React 18 + TS
  src/pages/                3 页(/ /hosts/:id /settings)
  src/components/           Layout / FilterBar / HostTable(@tanstack/react-virtual) / KpiGrid / ...
deploy/
  dut-pulse.service         systemd unit(跑 backend.app:app)
  postgres/                 docker-compose.yml(参考用)
scripts/install.sh          首次部署
scripts/upgrade.sh          升级
scripts/uninstall.sh        卸载
scripts/pg.sh               中控机 TimescaleDB 容器维护
scripts/remote.sh           本机 → 中控机 rsync + upgrade
scripts/smoke_full.sh       完整冒烟验收
docs/architecture.md        架构设计文档
```

## 本地开发

```bash
git clone <repo> dut-pulse && cd dut-pulse
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'

# 起一个本地 PG(测试用),然后让 backend 连它
docker run -d --name dut-pulse-pg-dev -p 5432:5432 \
    -e POSTGRES_DB=dutpulse -e POSTGRES_USER=dutpulse -e POSTGRES_PASSWORD=dutpulse \
    timescale/timescaledb:latest-pg16

export DUT_PULSE_DSN='postgres://dutpulse:dutpulse@127.0.0.1:5432/dutpulse'

# 后端 dev(无 scheduler、无 SSH)
DUT_PULSE_SCHED=0 .venv/bin/uvicorn backend.app:app --reload --port 28000

# 前端 dev
cd frontend && npm install && npm run dev
# → http://localhost:5173,代理 /api → :28000
```

测试:
```bash
.venv/bin/pytest -v              # 后端(testcontainers 自动起 timescaledb)
( cd frontend && npm test -- --run )  # 前端

# 已有外部 PG 时可跳过容器:
DUT_PULSE_TEST_DSN=postgres://... .venv/bin/pytest -v
```

## 中控机部署(详细)

前置:中控机一台,Debian 12 / Ubuntu 22.04+,已装 `python3 / npm / git / curl / systemd / docker`,且部署用户对每台目标主机有 `ssh root@<host>` 免密(见下节 "## SSH 免密配置")。

```bash
# 在中控机上(以你的部署用户身份)
git clone https://github.com/ZiYang-oyxy/dut-pulse.git ~/dut-pulse
cd ~/dut-pulse

# 1) 起 TimescaleDB 容器
cp .env.remote.example .env.remote && $EDITOR .env.remote
bash scripts/pg.sh up
bash scripts/pg.sh apply-schema
bash scripts/pg.sh verify

# 2) install.sh 用 DUT_USER 决定 systemd User=,DUT_PULSE_DSN 决定持久层
export DUT_USER=$(whoami)
export DUT_PULSE_DSN='postgres://dutpulse:<password>@127.0.0.1:5432/dutpulse'
sudo -E bash scripts/install.sh
```

成功后:
- 浏览器:`http://<center-host>:28000`
- 服务:`systemctl status dut-pulse`(systemd unit 跑 `backend.app:app`)
- 日志:`journalctl -u dut-pulse -f`
- PG 数据:`docker exec -it dut-pulse-pg psql -U dutpulse -d dutpulse`

添加主机:

```bash
cd ~/dut-pulse
.venv/bin/python -m backend.cli add-host root@<host-ip> \
    --hostname host-01 --category lab --group pool-a --tag big-mem
.venv/bin/python -m backend.cli list-hosts
```

下次 60s 内即被采集;也可 UI 上"Sample Now"立即触发。

## 升级

```bash
ssh <your-deploy-user>@<center-host>
cd ~/dut-pulse
git pull
bash scripts/upgrade.sh
```

`upgrade.sh` 会:同步 venv 依赖、重建 frontend/dist、`systemctl restart dut-pulse`、自检 `/health`。
若 `deploy/dut-pulse.service` 有变动,会提示重跑 `install.sh`。

### 从本机一键推送验证(快速迭代)

`scripts/remote.sh` 通过 `.env.remote`(gitignored)拿到中控机地址,本机 rsync + 远端 upgrade。

首次使用前需要配置部署目标:

```bash
cp .env.remote.example .env.remote
$EDITOR .env.remote   # 填 REMOTE_HOST / REMOTE_USER / DUT_USER / PG_* 等
```

`.env.remote` 已加入 `.gitignore`,不会进 git。

针对"改完一行就想看效果"的场景按改动范围选:

```bash
scripts/remote.sh sync-be   # 只改 backend/**:跳过前端构建 + smoke,典型 5-10s
scripts/remote.sh sync-fe   # 只改 frontend/**:跳过 pip,典型 30s 内(仍需 vite build)
scripts/remote.sh sync      # 完整:全做 + smoke,合并前最终验收用
```

底层就是 `SCOPE=backend|frontend|full scripts/upgrade.sh`。`sync-be/sync-fe` 默认跳 smoke,
要强跑加 `RUN_SMOKE=1`;`sync` 要跳 smoke 加 `SKIP_SMOKE=1`。

## 卸载

```bash
sudo bash scripts/uninstall.sh           # 默认保留 PG 数据
sudo bash scripts/uninstall.sh --purge   # 同时删除 /var/lib/dut-pulse(本地缓存)
bash   scripts/pg.sh purge               # 单独清 PG 容器 + 数据目录(危险,不可逆)
```

## SSH 免密配置

```bash
# 中控机上(部署用户):
ssh-keygen -t ed25519 -C 'dut-pulse@center' -f ~/.ssh/id_ed25519 -N ''
# 把公钥下发到每台目标主机:
ssh-copy-id root@<your-host>
# 验证:
ssh -o BatchMode=yes -o ConnectTimeout=5 root@<your-host> 'echo ok'
```

V1 直接复用 root;V2 计划:在每台目标主机加只读账号 `dutpulse` + 受限 `command=...,no-pty` SSH key。

## 跳板机场景(SSH ProxyJump)

某些目标主机中控机无法直连,需先登录跳板机。DUT Pulse 用 asyncssh 原生 ProxyJump 完成两段 SSH:

```
中控机 ──SSH──▶ 跳板机 ──SSH(隧道复用)──▶ 目标主机
```

CLI 添加带跳板的目标主机:

```bash
.venv/bin/python -m backend.cli add-host root@<host-ip> \
    --hostname host-N --category lab --group team-a \
    --jump jump@<bastion-ip>
```

省略 `--jump` 即直连(原行为)。中控机的公钥需**分别**加入跳板机和目标主机的 `~/.ssh/authorized_keys`。跳板段或目标段任一连接失败,host 标记为 `UNREACH`。

## 验收

完整冒烟(中控机上):
```bash
bash scripts/smoke_full.sh
```
期望 `PASS=8 FAIL=0`。第 4 项(heatmap 状态切换)需服务运行 ≥1 天 + 真实活动后才稳定通过。

## 故障排查

| 现象 | 排查 |
|---|---|
| `/health` 不通 | `systemctl status dut-pulse`、`journalctl -u dut-pulse --since '5 min ago'` |
| `/health` 返回 `DUT_PULSE_DSN not set` | systemd unit 缺 DSN —— 检查 `Environment=DUT_PULSE_DSN=` 是否被 `install.sh` 渲染 |
| PG 连不上 / 服务起不来 | `bash scripts/pg.sh status`、`bash scripts/pg.sh logs`、`bash scripts/pg.sh verify` |
| 列表 host state 全 UNREACH | 确认 `ssh root@<your-host>` 免密 work;查 `journalctl` 看 ssh stderr |
| summary STALE 异常多 | 检查 `stale_days` 设置;`bash scripts/pg.sh psql 'SELECT * FROM sessions ORDER BY login_ts DESC LIMIT 10'` |
| 前端白屏 | 检查 `frontend/dist/index.html` 是否存在;`upgrade.sh` 是否成功;浏览器 devtool Network 看 `/api/*` 是否 200 |
| 改了 unit 不生效 | `sudo systemctl daemon-reload && sudo systemctl restart dut-pulse` |

DB 直接查:
```bash
bash scripts/pg.sh psql '\dt'
bash scripts/pg.sh psql 'SELECT * FROM hosts;'
bash scripts/pg.sh psql \
    'SELECT host_id, ts, state, error FROM samples ORDER BY ts DESC LIMIT 10;'
```

## Pre-commit secret scanning(可选)

仓库已配置 `.gitleaks.toml`,推荐安装 [gitleaks](https://github.com/gitleaks/gitleaks) 防止误把私有 IP / 密码 / SSH key 提交进来:

```bash
brew install gitleaks   # macOS
gitleaks detect --source .
```

任何 `dut_hosts.txt` / `.env.remote` 这类含真实凭据的文件,本仓库 `.gitignore` 已默认拦截。

## License

License: TBD(暂未声明)。Owner: ziyang。
