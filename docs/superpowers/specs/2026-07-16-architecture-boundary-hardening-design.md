# 架构边界收口设计

## 目标

消除预约功能复核中发现的三个工程隐患，同时保持采集、状态判定、PG 持久层和通用 overlay provider 契约不变。

## 设计

### 响应式边界

新增 `frontend/src/lib/useMediaQuery.ts`，以 `window.matchMedia` 和 `useSyncExternalStore` 提供可订阅、SSR-safe 的媒体查询结果。`HostTable` 使用 `(max-width: 767px)` 决定只挂载移动卡片或桌面虚拟表格，不再自行监听 `resize` 或读取 `innerWidth`。

### Telemetry 语义

overlay telemetry 继续保存在应用进程内，避免健康检查写 PG 或依赖额外基础设施。快照新增固定字段 `scope: "process"` 和当前 `process_id`，使多 worker 场景下的局部语义显式可见。当前 systemd 仅启动一个 Uvicorn worker，因此生产行为不变。

### 部署迁移

`upgrade.sh` 在同步后、构建前执行幂等的 `cleanup_legacy_paths`，仅处理本版本白名单中已明确废弃的路径 `backend/api`。该目录已在生产机只读确认仅包含旧 `.pyc`；迁移仍会逐项检查内容，只允许目录和 `.pyc`，发现源码、数据或 symlink 时拒绝删除并中止升级。`remote.sh` 在 rsync 阶段保护 `backend/api/`，避免其内部被排除的 `__pycache__` 造成首次同步警告，随后由受控迁移清理；同时排除 `*.egg-info/`，避免同步本机构建元数据。不使用 `--delete-excluded`，以保护 `.venv`、远端数据和其他排除目录。

## 验收

- 媒体查询初始值、运行时切换和无浏览器环境 fallback 有自动化测试；HostTable 桌面/移动测试通过。
- `/health.overlay` 明确返回 process scope 和正整数 PID，原有成功/失败 telemetry 测试继续通过。
- legacy cleanup 对目标目录存在/不存在均幂等，且不触及其他目录；远端同步不再出现 `backend/api` 无法删除或同步 `*.egg-info`。
- 完整前后端测试、前端构建、生产 7/7 smoke 和真实浏览器移动/桌面验收通过。
