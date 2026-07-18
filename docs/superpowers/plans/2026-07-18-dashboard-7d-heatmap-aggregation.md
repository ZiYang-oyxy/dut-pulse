# Dashboard 7D Heatmap Aggregation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将首页 7D 热力图聚合为 28 个 6 小时桶，并保持三条热力数组等长和详情页小时级精度。

**Architecture:** 复用 `backend.app` 中 `/api/hosts` 的现有 `WINDOW_SPECS` 数据驱动聚合，只调整 7D 的桶数与桶宽。API 返回结构和前端渲染无需变化；契约测试覆盖三个首页窗口，已有详情页测试继续保护钻取粒度。

**Tech Stack:** Python 3.11、FastAPI、asyncpg、pytest、PostgreSQL/TimescaleDB

## Global Constraints

- 首页 `7D` 必须完整覆盖 7 天，精确为 28 个 6 小时桶。
- `heatmap`、`login_heatmap`、`reboot_heatmap` 必须等长。
- 首页 `24h=24×1h`、`30d=30×1d` 和详情页 `7d=168×1h` 保持不变。
- 不修改 API 字段结构或前端组件。

---

### Task 1: 首页窗口桶契约

**Files:**
- Modify: `tests/test_app_hosts_heatmap.py`
- Modify: `backend/app.py:288`

**Interfaces:**
- Consumes: `GET /api/hosts?window={24h|7d|30d}`。
- Produces: 每台主机的 `heatmap`、`login_heatmap`、`reboot_heatmap` 数组；桶数分别为 24、28、30。

本机无 Docker 时 PG fixture 会按项目规则 skip；因此同一测试文件先用模块级
`DASHBOARD_WINDOW_SPECS` 断言产生可观察的 RED/GREEN，再由 API 参数化测试覆盖完整契约。

- [x] **Step 1: 写失败的 API 契约测试**

```python
import pytest

import backend.app as app_module


def test_dashboard_window_specs():
    assert getattr(app_module, "DASHBOARD_WINDOW_SPECS", None) == {
        "24h": (24, 3600),
        "7d": (28, 21600),
        "30d": (30, 86400),
    }


@pytest.mark.parametrize(
    ("window", "expected_count"),
    [("24h", 24), ("7d", 28), ("30d", 30)],
)
async def test_dashboard_window_bucket_counts(app_client, pg_repo, window, expected_count):
    client, _ = app_client
    hid = await _add_host(pg_repo)

    r = await client.get("/api/hosts", params={"window": window})

    assert r.status_code == 200
    [host] = [item for item in r.json()["hosts"] if item["id"] == hid]
    assert len(host["heatmap"]) == expected_count
    assert len(host["login_heatmap"]) == expected_count
    assert len(host["reboot_heatmap"]) == expected_count
```

- [x] **Step 2: 运行测试并确认 RED**

Run: `.venv/bin/pytest tests/test_app_hosts_heatmap.py::test_dashboard_window_specs -v`

Expected: FAIL，模块尚未提供 `DASHBOARD_WINDOW_SPECS`。

- [x] **Step 3: 写最小实现**

在模块级增加首页窗口配置，并让 `/api/hosts` 路由使用它：

```python
DASHBOARD_WINDOW_SPECS = {"24h": (24, 3600), "7d": (28, 21600), "30d": (30, 86400)}
```

- [x] **Step 4: 运行相关测试并确认 GREEN**

Run: `.venv/bin/pytest tests/test_app_hosts_heatmap.py tests/test_app_host_detail_buckets.py -v`

Expected: 全部通过，且详情页 7D 仍为 168 个 1 小时桶。

- [x] **Step 5: 运行静态检查和更广回归**

Run: `.venv/bin/ruff check backend tests`

Run: `.venv/bin/pytest -v`

Expected: lint 通过；测试通过，依赖不可用的 PG 测试仅按既有 fixture 规则 skip。

- [x] **Step 6: 提交实现**

```bash
git add backend/app.py tests/test_app_hosts_heatmap.py docs/superpowers/plans/2026-07-18-dashboard-7d-heatmap-aggregation.md
git commit -m "fix(dashboard): aggregate 7d heatmap buckets"
```

### Task 2: 中控机部署与真实数据验收

**Files:**
- No source changes expected.

**Interfaces:**
- Consumes: `.env.remote`、`scripts/remote.sh sync`、SSH tunnel。
- Produces: 已重启且健康的生产服务，以及真实数据桶数验收结果。

- [ ] **Step 1: 部署预检**

运行 `git status --short`、检查 `.env.remote`，并用 BatchMode SSH 验证中控机可达。确认 rsync 工作树范围只有本次预期内容。

- [ ] **Step 2: 执行完整同步**

Run: `./scripts/remote.sh sync`

Expected: 输出包含 `OK — upgrade healthy` 和 `active`；smoke 1–7 通过。若仅第 8 步因生产环境无 pytest 失败，按既有已知噪音判定部署成功。

- [ ] **Step 3: 验证生产 API**

经 SSH tunnel 请求三个窗口，断言真实主机的三条数组长度集合分别为 `24h={24}`、`7d={28}`、`30d={30}`，且对应窗口内三条数组逐主机等长。

- [ ] **Step 4: 验证生产页面**

打开首页并切换 `7D`，确认主机行热力条为 28 格、登录/重启频次条对齐，页面无可见错误。

- [ ] **Step 5: 收尾检查**

运行 `git status --short`，确认没有本次测试或浏览器验证产生的未预期文件。
