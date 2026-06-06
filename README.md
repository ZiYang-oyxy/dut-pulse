# DUT Pulse

> Real-time occupancy monitor for shared Linux hosts.

DUT Pulse 是一个面向**共享 Linux 主机池**的实时占用监控工具:从一台中控机出发,定时 SSH 拉取每台目标机器的负载/会话/磁盘,经 5 状态规则定级,写入本地 SQLite,通过 Web UI 展示热力条。最初为芯片测试机(DUT,Device Under Test)场景开发,但适用于任何"一组人共用一组 Linux 服务器,需要看谁在用、什么时候空闲"的场合 —— FPGA 实验室、AI 训练机房、性能测试机池、CI runner 集群等。

**Highlights**:
- 被监控机器**零安装**(只需 SSH 可达 + 一条普通用户 shell)
- 5 状态语义:占用 / 在用 / 空跑 / 空闲 / 失联,见下方对照表
- 90 天历史保留(SQLite + WAL),可视化每台机器的占用热力条
- FastAPI + Vite + React 18,单文件 systemd 服务,Debian/Ubuntu 一键部署

详细架构见 `docs/architecture.md`。

```
浏览器 ──HTTP──▶ 中控机 (FastAPI :28000) ──SSH──▶ 目标主机 × N
                       │
                       └─ SQLite (WAL, 90d retention)
```

## Quick start

前置:中控机一台(Debian 12 / Ubuntu 22.04+,已装 `python3 / npm / git / curl / systemd`),目标机器 SSH 可达且配置好免密(见 `scripts/setup_dut_keys.sh`)。

```bash
# 1) 在中控机克隆
git clone https://github.com/ZiYang-oyxy/dut-pulse.git
cd dut-pulse

# 2) 首次安装(显式指定服务运行账户)
export DUT_USER=$(whoami)
sudo -E bash scripts/install.sh

# 3) 加几台目标机器
.venv/bin/python -m backend.cli add-host root@192.0.2.10 \
    --hostname host-01 --category lab --group pool-a
.venv/bin/python -m backend.cli list-hosts

# 4) 浏览器打开 http://<center-host>:28000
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
| STALE    | 沉寂 | 虚线 | 距上次登录 > stale_days(叠加 flag,非独立状态) |

> UI 中文名以 `frontend/src/lib/states.ts` 的 `STATE_INFO`(及主页"状态说明"弹层)为权威。
> 注意:BUSY 的 UI 文案是"占用"而非"在用"——"在用"对应 OCCUPIED(中负载场景)。

"有人在用"靠**进程谱系**判定:祖先链含 sshd(且子树有 pts)/ tmux / screen / dtach 或控制终端是 pts → 用户态进程。本工具不识别"谁",只判断"机器在不在被使用"。

BUSY 的 load 触发是双段公式:小核机看绝对下限 `load_busy_min`(默 4),大核机看比例 `load_busy_thr × nproc`(默 0.1 × nproc),取较大者。例如 8 核机 load_5m≥4 触发,192 核机 load_5m≥19.2 触发。

阈值 `load_busy_thr` / `load_busy_min` / `active_idle_min` / `stale_days` 在设置页可调,热加载。
`user_proc_cpu_pct`(默 10) / `user_proc_rss_mib`(默 1024)定义 detached 用户进程升 BUSY 的阈值,在 `backend/settings_defaults.py`,需直改 DB 调整。

## 仓库布局

```
backend/                    FastAPI + collector + scheduler
  app.py                    create_app() 工厂(dev 入口)
  main.py                   prod 入口(系带 AsyncSshExecutor)
  api/                      5 个 endpoint
  collector.py              单台采集 + 解析 + 写库
  scheduler.py              APScheduler tick + 优先队列 + prune cron
  parser.py                 远端 stdout → 结构化字段
  state_engine.py           5 状态判定纯函数
  db.py                     SQLite 数据层
frontend/                   Vite + React 18 + TS
  src/pages/                3 页(/ /hosts/:id /settings)
  src/components/           Layout / FilterBar / HostTable / KpiGrid / ...
deploy/dut-pulse.service    systemd unit
scripts/install.sh          首次部署
scripts/upgrade.sh          升级
scripts/uninstall.sh        卸载
scripts/smoke_full.sh       完整冒烟验收
docs/architecture.md        架构设计文档
```

## 本地开发

```bash
git clone <repo> dut-pulse && cd dut-pulse
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'

# 后端 dev(无 scheduler、无 SSH)
.venv/bin/uvicorn backend.app:app --reload --port 28000

# 前端 dev
cd frontend && npm install && npm run dev
# → http://localhost:5173,代理 /api → :28000
```

测试:
```bash
.venv/bin/pytest -v              # 后端
( cd frontend && npm test -- --run )  # 前端
bash scripts/smoke_api.sh        # API 冒烟
bash scripts/smoke_frontend.sh   # 前端冒烟
```

## 中控机部署(详细)

前置:中控机一台,Debian 12 / Ubuntu 22.04+,已装 `python3 / npm / git / curl / systemd`,且部署用户对每台目标主机有 `ssh root@<host>` 免密(见下节 "## SSH 免密配置")。

```bash
# 在中控机上(以你的部署用户身份)
git clone https://github.com/ZiYang-oyxy/dut-pulse.git ~/dut-pulse
cd ~/dut-pulse

# install.sh 用 DUT_USER 环境变量决定 systemd User=
export DUT_USER=$(whoami)
sudo -E bash scripts/install.sh
```

成功后:
- 浏览器:`http://<center-host>:28000`
- 服务:`systemctl status dut-pulse`
- 日志:`journalctl -u dut-pulse -f`
- DB:`/var/lib/dut-pulse/db.sqlite`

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
$EDITOR .env.remote   # 填 REMOTE_HOST / REMOTE_USER / DUT_USER 等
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

`upgrade.sh` 也会缓存 `frontend/node_modules/.dut-pulse-lock-stamp`,`package-lock.json` 没变就跳过 `npm ci`。

## 卸载

```bash
sudo bash scripts/uninstall.sh           # 默认保留 DB
sudo bash scripts/uninstall.sh --purge   # 同时删除 /var/lib/dut-pulse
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

### 配置

CLI 添加带跳板的目标主机:

```bash
.venv/bin/python -m backend.cli add-host root@<host-ip> \
    --hostname host-N --category lab --group team-a \
    --jump jump@<bastion-ip>
```

省略 `--jump` 即直连(原行为)。已存在的 host 改跳板配置目前需直接更新 DB(后续会加 PATCH endpoint)。

### 密钥要求

中控机的公钥必须**分别**加入:
- 跳板机的 `~/.ssh/authorized_keys`
- 目标主机的 `~/.ssh/authorized_keys`(沿用 `scripts/setup_dut_keys.sh`)

两段共用中控机的 `~/.ssh/id_*` 私钥。跳板机本身要允许端口转发(默认开)。

### 失败语义

跳板段或目标段任一连接失败,host 标记为 `UNREACH`,具体段错误在采样的 stderr 中可见(asyncssh 原生信息),便于运维定位是跳板挂了还是目标主机挂了。

## 验收

完整冒烟:
```bash
bash scripts/smoke_full.sh
```
期望 `PASS=8 FAIL=0`。第 4 项(heatmap 状态切换)需服务运行 ≥1 天 + 真实活动后才稳定通过。

## 故障排查

| 现象 | 排查 |
|---|---|
| `/health` 不通 | `systemctl status dut-pulse`、`journalctl -u dut-pulse --since '5 min ago'` |
| 列表 host state 全 UNREACH | 确认 `ssh root@<your-host>` 免密 work;查 `journalctl` 看 ssh stderr |
| summary STALE 异常多 | 检查 `stale_days` 设置;`sessions` 表是否有当日登录(`sqlite3 /var/lib/dut-pulse/db.sqlite 'SELECT * FROM sessions ORDER BY login_ts DESC LIMIT 10'`) |
| 前端白屏 | 检查 `frontend/dist/index.html` 是否存在;`upgrade.sh` 是否成功;浏览器 devtool Network 看 `/api/*` 是否 200 |
| 改了 unit 不生效 | `sudo systemctl daemon-reload && sudo systemctl restart dut-pulse` |

DB 直接查:
```bash
sqlite3 /var/lib/dut-pulse/db.sqlite '.tables'
sqlite3 /var/lib/dut-pulse/db.sqlite 'SELECT * FROM hosts;'
sqlite3 /var/lib/dut-pulse/db.sqlite \
    'SELECT host_id, ts, state, error FROM samples ORDER BY ts DESC LIMIT 10;'
```

## Pre-commit secret scanning(可选)

仓库已配置 `.gitleaks.toml`,推荐安装 [gitleaks](https://github.com/gitleaks/gitleaks) 防止误把私有 IP / 密码 / SSH key 提交进来:

```bash
brew install gitleaks   # macOS
# 或 https://github.com/gitleaks/gitleaks/releases 下其他平台

# 一次扫描:
gitleaks detect --source .

# 接入 git pre-commit hook:
cat > .git/hooks/pre-commit <<'EOF'
#!/bin/sh
gitleaks protect --staged --no-banner
EOF
chmod +x .git/hooks/pre-commit
```

任何 `dut_hosts.txt` / `.env.remote` 这类含真实凭据的文件,本仓库 `.gitignore` 已默认拦截。

## License

License: TBD(暂未声明)。Owner: ziyang。
