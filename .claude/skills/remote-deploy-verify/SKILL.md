---
name: remote-deploy-verify
description: Use when deploying dut-pulse changes to the 中控机 (production) via scripts/remote.sh and verifying them against real data — picking sync scope, judging smoke pass/fail, opening the tunnel, and self-testing the live page with curl/browser.
---

# 中控机部署 + 实机验证(dut-pulse)

把工作区改动推到中控机生产实例并在真实数据上验证。底层是 `scripts/remote.sh`(rsync **当前工作树** → 远端 `upgrade.sh` → smoke);生产只绑 `127.0.0.1:28000`,验证必须经 ssh tunnel。

**核心原则:rsync 推的是工作树而非某个 commit** —— 所以「部署什么」= 此刻 `git status` 里的全部改动,不是你以为的那几个文件。

## 何时用

- 改了 backend / frontend,本地测试已过,要上中控机看真实数据效果
- 要判断一次 `remote.sh sync` 到底成功没有(smoke 有已知误报)
- 要从本机访问生产页面做 curl / 浏览器自测

## 前置预检(省一次失败的 sync)

```bash
git status --short                  # rsync 推工作树 → 确认要上的改动范围与预期一致
[[ -f .env.remote ]] || echo MISSING_ENV   # 缺则按 remote.sh 头部注释创建
set -a && source .env.remote && set +a
timeout 15 ssh -o BatchMode=yes -o ConnectTimeout=10 "$REMOTE_USER@$REMOTE_HOST" 'echo SSH_OK'
```

SSH 预检通过再 sync,否则会推到一半失败。`no-git-or-path`(远端无 .git)正常 —— rsync 排除了 `.git/`。

## 选 scope

| 改了什么 | 命令 | 行为 |
|---|---|---|
| 前后端都改 / 不确定 | `./scripts/remote.sh sync` | rsync + `SCOPE=full`(pip + `npm run build` 重建 dist)+ smoke |
| 只后端 | `./scripts/remote.sh sync-be` | 跳前端构建 + 跳 smoke |
| 只前端 | `./scripts/remote.sh sync-fe` | 跳 pip + 跳 smoke |

**坑:`sync-be` 不重建 dist。** 若工作树混有前端改动却走 `sync-be`,前端**源码**被推上去但线上 `dist` 不变 → 前后端不一致。工作树混改时,要么 `git stash push -- frontend/` 再 `sync-be`,要么直接走 `sync`。后端改了 API 返回结构时,默认走 `sync`。

## 判断成功(关键:smoke 的已知噪音)

看 sync 输出里这几行:

| 信号 | 含义 |
|---|---|
| `OK — upgrade healthy` + `active` | restart 后 `/health` 通过 —— **核心成功标志** |
| `FAIL — service did not become healthy` | 起不来,脚本自动 dump status + journalctl |
| smoke `[1..7/8] OK` | 业务验收(summary/heatmap/STALE/UNREACH)通过 |

**smoke 第 8 步 `pytest` 必然 FAIL —— 这是已知噪音,不是回归。** 原因:`upgrade.sh` 只 `pip install -e .`(非 `.[dev]`),生产 `.venv` **没有 pytest**。报错形如 `.venv/bin/pytest: No such file or directory`。**只要 1–7 OK 且 upgrade healthy,部署就是成功的。** 别去生产机装 pytest「修」它。

`PASS=7 FAIL=1` + sync 退出码 1 是预期结局。需要时复跑只验收:`./scripts/remote.sh smoke`。

## 开 tunnel

```bash
./scripts/remote.sh tunnel   # 前台 ssh -N -L 28000:127.0.0.1:28000,阻塞;后台跑它
```

**坑:端口已占用 ≠ 没法验证。** 若报 `bind [127.0.0.1]:28000: Address already in use`,通常是已有一条到中控机的 tunnel 在跑 —— 先直接探一下,**能通就复用,不用再开**:

```bash
curl -s --max-time 8 http://localhost:28000/api/summary    # 通了就用已有 tunnel
```

新开的那条因冲突失败无害,`TaskStop` 掉即可。本机 dev uvicorn 也占 28000 —— 那才是真冲突,改 `.env.remote` 的 `LOCAL_PORT`。

## 实机验证 recipe(真实数据)

回归判断靠**语义不变量**(无法和改动前逐字节 diff,生产已是新版)。窗口桶数是最硬的不变量:

```bash
P=28000
for w in 24h 7d 30d; do
  curl -s "http://localhost:$P/api/hosts?window=$w" \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); print(sys.argv[1], {len(h["heatmap"]) for h in d["hosts"]})' "$w"
done
# 期望:24h→{24}  7d→{84}  30d→{30};login_heatmap 与 heatmap 等长
```

state 过滤(若改了过滤逻辑)—— 验证子集 + 聚合字段没被优化弄空:

```bash
curl -s "http://localhost:$P/api/hosts?state=UNREACH" \
  | python3 -c 'import json,sys; hs=json.load(sys.stdin)["hosts"]; print("n=",len(hs),"all_match=",all(h["state"]=="UNREACH" for h in hs),"heatmap_lens=",sorted({len(h["heatmap"]) for h in hs}))'
```

> 实机数会随 30s 轮询自然波动(curl 时 16 台、浏览器再看 15 台都正常)—— 别当 bug。

## 浏览器自测(踩坑已固化)

服务已在 28000 跑,**不用 `with_server.py`**。venv 无 playwright → 用挂载的 **playwright MCP 浏览器**,别往 venv 装。

MCP profile 被锁(`Browser is already in use` / `use --isolated`):
```bash
PROF="$HOME/Library/Caches/ms-playwright/mcp-chrome-b097e6e"
pkill -f mcp-chrome-b097e6e; sleep 1; rm -f "$PROF"/Singleton*
```

验证 hover tooltip(本项目热力条用**容器级事件委托**)时的两个坑:

1. **`data-testid` 不唯一** —— 每行都有 `heatbar-cell-0`。用 `'[data-testid^="host-row-"]').first().locator(...)` 限定行,别裸选 testid(strict mode violation)。
2. **派发合成 `mouseleave` 不触发 React `onMouseLeave`** —— React 由 mouseout + relatedTarget 派生 leave。验证 enter/leave 必须用**真实指针**(`cell.hover()` → `page.mouse.move(3,3)`),`evaluate` 里 `dispatchEvent` 只能验 enter。

`browser_evaluate` 数 DOM(行数 / heatbar 数 / cell 有无 `data-idx`)+ `browser_run_code_unsafe` 真实指针验交互,组合够用。

## 收尾清理

```bash
git status --short        # 看测试产物
```

`.playwright-mcp/` 已被 `.gitignore` 忽略(不必管)。自己产生的截图(`*.png`)删掉。**不动不是你本次产生的 untracked 文件。**

## Common Mistakes

| 错 | 对 |
|---|---|
| 以为只推了 hosts.py | rsync 推**整个工作树** → 先 `git status` 核对范围 |
| sync 退出码 1 / smoke FAIL → 判定部署失败 | 看是不是**只有第 8 步 pytest** FAIL;1–7 OK + healthy = 成功 |
| 去生产机装 pytest 修 smoke 第 8 步 | 生产本就不装 dev 依赖,这是设计;无视它 |
| 端口占用就放弃验证 | 先 curl 探已有 tunnel,能通就复用 |
| 裸用 `[data-testid="heatbar-cell-0"]` hover | 每行都有 → 用 `host-row` 限定首行 |
| `dispatchEvent('mouseleave')` 验 tooltip 消失 | React 不认;用真实 `page.mouse.move` |
| `sync-be` 上含前端改动的工作树 | dist 不重建 → 前后端不一致;stash 前端或走 full `sync` |
