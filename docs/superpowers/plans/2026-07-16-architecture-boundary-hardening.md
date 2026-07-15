# Architecture Boundary Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 收口响应式渲染、provider telemetry 语义和远端遗留目录迁移三个架构边界。

**Architecture:** 前端断点由独立 hook 管理；telemetry 保持 process-local 但对外显式声明作用域；部署脚本用白名单迁移清理单个已知 legacy 路径。核心采集、状态引擎、Repo 和 provider 接口不变。

**Tech Stack:** React 18、TypeScript、Vitest、Python 3.11、FastAPI、pytest、Bash、systemd。

## Global Constraints

- 所有行为修改必须先观察到对应测试失败，再写最小实现。
- 不新增依赖，不修改数据库 schema，不引入 PG telemetry 写入。
- 不使用 `rsync --delete-excluded`，不清理白名单以外的远端路径。

---

### Task 1: 统一媒体查询 Hook

**Files:**
- Create: `frontend/src/lib/useMediaQuery.ts`
- Create: `frontend/src/lib/useMediaQuery.test.tsx`
- Modify: `frontend/src/components/HostTable.tsx`
- Modify: `frontend/src/components/HostTable.test.tsx`

**Interfaces:**
- Produces: `useMediaQuery(query: string, serverFallback?: boolean): boolean`
- Consumes: browser `matchMedia`; HostTable consumes `(max-width: 767px)`.

- [ ] **Step 1: Write failing hook and HostTable tests**

  测试初始 `matches`、`change` 事件、缺失 `matchMedia` fallback，并把移动卡片测试改为媒体查询 mock。

- [ ] **Step 2: Verify RED**

  Run: `npm test -- --run src/lib/useMediaQuery.test.tsx src/components/HostTable.test.tsx`

  Expected: FAIL because `useMediaQuery` does not exist and HostTable still reads `innerWidth`.

- [ ] **Step 3: Implement hook and migrate HostTable**

  使用 `useMemo` 缓存 `MediaQueryList`，以 `useSyncExternalStore` 订阅 `change`；无 `window.matchMedia` 时返回 `serverFallback`。删除 HostTable 的 `useEffect`、`useState` 断点逻辑。

- [ ] **Step 4: Verify GREEN**

  Run: `npm test -- --run src/lib/useMediaQuery.test.tsx src/components/HostTable.test.tsx src/pages/DashboardPage.test.tsx`

  Expected: all pass.

### Task 2: 显式 Process-scoped Telemetry

**Files:**
- Modify: `backend/overlay.py`
- Modify: `tests/test_app_health.py`
- Modify: `tests/test_app_overlay.py`

**Interfaces:**
- Extends: `OverlayTelemetry.snapshot() -> dict[str, object]`
- Produces fields: `scope="process"`, `process_id=os.getpid()`.

- [ ] **Step 1: Write failing health tests**

  断言未配置和已配置 provider 的快照都包含固定 scope 与正整数 PID。

- [ ] **Step 2: Verify RED**

  Run: `.venv/bin/pytest -q tests/test_app_health.py tests/test_app_overlay.py`

  Expected: FAIL with missing `scope` / `process_id`.

- [ ] **Step 3: Implement snapshot fields**

  在 `backend/overlay.py` 导入 `os`，只在生成快照时读取 PID；不改变调用计数和 fail-open 路径。

- [ ] **Step 4: Verify GREEN**

  Run: `.venv/bin/pytest -q tests/test_app_health.py tests/test_app_overlay.py tests/test_overlay_normalize.py`

  Expected: all runnable tests pass.

### Task 3: 受控 Legacy 迁移

**Files:**
- Modify: `scripts/upgrade.sh`
- Modify: `scripts/remote.sh`
- Create: `scripts/_migrations.sh`
- Modify: `tests/remote-health-config-smoke.sh`
- Create: `tests/upgrade-legacy-cleanup-smoke.sh`

**Interfaces:**
- Produces: `cleanup_legacy_paths(repo: path)` in `scripts/_migrations.sh`.
- Deletes only: the exact versioned whitelist path `<repo>/backend/api`.

- [ ] **Step 1: Write failing shell tests**

  在临时目录创建 `backend/api/__pycache__/*.pyc` 和相邻保留目录，执行 cleanup 后断言仅 legacy 路径消失；再放入 `.py` 文件并断言迁移拒绝删除；静态断言 remote rsync 排除 `*.egg-info/`。

- [ ] **Step 2: Verify RED**

  Run: `bash tests/upgrade-legacy-cleanup-smoke.sh && bash tests/remote-health-config-smoke.sh`

  Expected: FAIL because cleanup and exclusion do not exist.

- [ ] **Step 3: Implement whitelist cleanup and exclusion**

  将清理函数放入 `scripts/_migrations.sh`，只允许目录和 `.pyc` 后再删除；`upgrade.sh` source 后在构建前调用。为 `remote.sh` 添加 `--exclude='backend/api/'` 和 `--exclude='*.egg-info/'`。

- [ ] **Step 4: Verify GREEN and idempotency**

  Run: `bash tests/upgrade-legacy-cleanup-smoke.sh && bash tests/remote-health-config-smoke.sh && bash -n scripts/upgrade.sh scripts/remote.sh`

  Expected: both smoke scripts pass twice and syntax checks pass.

### Task 4: 完整验证与生产闭环

**Files:**
- Verify all modified files and deployed runtime.

- [ ] **Step 1: Run local verification**

  Run: `.venv/bin/ruff check backend tests`; `.venv/bin/pytest -q`; `(cd frontend && npm test -- --run --reporter=dot)`; `(cd frontend && npm run build)`; `git diff --check`.

- [ ] **Step 2: Commit intentional scope**

  Commit spec/plan and implementation with Conventional Commit messages; confirm `git status --short` is empty.

- [ ] **Step 3: Deploy and verify production**

  Run: `scripts/remote.sh sync`; `scripts/remote.sh smoke`.

  Expected: sync has no `backend/api` delete warning or `*.egg-info` transfer; smoke reports `PASS=7 FAIL=0`.

- [ ] **Step 4: Browser and health verification**

  Verify desktop table, 390px mobile cards, zero page overflow, and `/health.overlay.scope == "process"` with positive `process_id`.
