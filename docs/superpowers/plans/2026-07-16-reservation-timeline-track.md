# Reservation Timeline Track Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在主机详情时间线最上方增加预订区间轨道，并移除下方独立预订列表。

**Architecture:** 复用详情 API 已有的 `overlay.entries`，由 `HostDetailPage` 传给 `StateTimeline`。时间线内部用独立 `ReservationBand` 将绝对时间裁剪到 bucket 窗口并转换为百分比定位；现有 provider、后端接口和状态轨道均不修改。

**Tech Stack:** React 18、TypeScript、Tailwind CSS、Vitest、Testing Library

## Global Constraints

- 时间线顺序固定为“预订 / 登录 / 重启 / 状态”。
- 预订色块内只显示居中的 `entry.label`，不得显示“进行中”。
- 删除详情页时间线下方的独立预订列表，保留主机头部标记。
- 无窗口内预订时不渲染空的预订轨道。
- 不修改 provider 或后端 API。

---

### Task 1: 预订区间轨道

**Files:**
- Modify: `frontend/src/components/StateTimeline.tsx`
- Test: `frontend/src/components/StateTimeline.test.tsx`

**Interfaces:**
- Consumes: `OverlayEntry`、`TimelineBuckets`、现有 `CellTooltip`
- Produces: `StateTimeline` 新属性 `overlayEntries?: OverlayEntry[]`；DOM test id `timeline-reservation-row` 和 `timeline-reservation-{index}`

- [ ] **Step 1: 写入轨道顺序和姓名显示的失败测试**

在 `StateTimeline.test.tsx` 增加一个覆盖当前窗口的预订：

```tsx
test("renders reservation as the first track with centered label", () => {
  const buckets = makeBuckets();
  renderWithProviders(
    <StateTimeline
      segments={[{ ts: buckets.start_ts, state: "FREE", duration_sec: 86400 }]}
      buckets={buckets}
      window="24h"
      overlayEntries={[{
        start_ts: buckets.start_ts + 3600,
        end_ts: buckets.start_ts + 10800,
        label: "alice",
        detail: "project-a",
      }]}
    />,
  );

  const tracks = screen.getByTestId("timeline-tracks");
  expect(tracks.firstElementChild).toBe(screen.getByTestId("timeline-reservation-row"));
  expect(screen.getByTestId("timeline-reservation-0")).toHaveTextContent("alice");
  expect(screen.queryByText("进行中")).not.toBeInTheDocument();
});
```

- [ ] **Step 2: 运行测试并确认因缺少新属性/轨道而失败**

Run: `cd frontend && npm test -- --run src/components/StateTimeline.test.tsx`

Expected: FAIL，错误指向 `overlayEntries` 尚未定义或 `timeline-reservation-row` 不存在。

- [ ] **Step 3: 写入窗口裁剪、窗口外和非法区间的失败测试**

```tsx
test("clips reservations to the bucket window and ignores invisible ranges", () => {
  const buckets = makeBuckets();
  const end = buckets.start_ts + buckets.count * buckets.bucket_sec;
  renderWithProviders(
    <StateTimeline
      segments={[{ ts: buckets.start_ts, state: "FREE", duration_sec: 86400 }]}
      buckets={buckets}
      window="24h"
      overlayEntries={[
        { start_ts: buckets.start_ts - 3600, end_ts: buckets.start_ts + 7200, label: "alice", detail: "a" },
        { start_ts: end + 1, end_ts: end + 3600, label: "outside", detail: "b" },
        { start_ts: buckets.start_ts + 100, end_ts: buckets.start_ts + 100, label: "invalid", detail: "c" },
      ]}
    />,
  );

  expect(screen.getByTestId("timeline-reservation-0")).toHaveStyle({ left: "0%" });
  expect(screen.queryByText("outside")).not.toBeInTheDocument();
  expect(screen.queryByText("invalid")).not.toBeInTheDocument();
});
```

- [ ] **Step 4: 实现最小预订轨道**

在 `StateTimeline.tsx`：

```tsx
interface Props {
  segments: TimelineSegment[];
  buckets?: TimelineBuckets;
  window?: Window;
  onWindowChange?: (w: Window) => void;
  overlayEntries?: OverlayEntry[];
}

interface PositionedReservation {
  entry: OverlayEntry;
  sourceIndex: number;
  leftPct: number;
  widthPct: number;
}

function positionReservations(entries: OverlayEntry[], buckets: TimelineBuckets): PositionedReservation[] {
  const windowStart = buckets.start_ts;
  const windowEnd = windowStart + buckets.count * buckets.bucket_sec;
  const span = windowEnd - windowStart;
  if (span <= 0) return [];
  return entries.flatMap((entry, sourceIndex) => {
    if (entry.end_ts <= entry.start_ts) return [];
    const start = Math.max(entry.start_ts, windowStart);
    const end = Math.min(entry.end_ts, windowEnd);
    if (end <= start) return [];
    return [{
      entry,
      sourceIndex,
      leftPct: ((start - windowStart) / span) * 100,
      widthPct: ((end - start) / span) * 100,
    }];
  });
}
```

新增 `ReservationBand`，轨道高度为 18px，区间块绝对定位，姓名使用 `flex items-center justify-center overflow-hidden text-ellipsis whitespace-nowrap` 居中。组件通过 `onMouseEnter/onMouseLeave` 接入 `CellTooltip`，tooltip 显示 `label`、`detail` 和 `formatTsShort(start_ts) – formatTsShort(end_ts)`。

在 `timeline-tracks` 内最先条件渲染预订行，然后依次保留登录、重启和状态；`NOW` 继续使用容器的 `top-0 bottom-0` 贯穿全部可见轨道。仅当 `positionReservations(...)` 非空时渲染预订图例“预订占用”。

- [ ] **Step 5: 运行组件测试并确认通过**

Run: `cd frontend && npm test -- --run src/components/StateTimeline.test.tsx`

Expected: PASS，现有时间线用例和新增预订用例全部通过。

- [ ] **Step 6: 提交轨道实现**

```bash
git add frontend/src/components/StateTimeline.tsx frontend/src/components/StateTimeline.test.tsx
git commit -m "feat: add reservation timeline track"
```

### Task 2: 详情页接线并删除预订列表

**Files:**
- Modify: `frontend/src/pages/HostDetailPage.tsx`
- Modify: `frontend/src/App.test.tsx`

**Interfaces:**
- Consumes: `HostDetail.overlay?.entries`、Task 1 的 `StateTimeline.overlayEntries`
- Produces: 详情页只通过时间线呈现预订区间，不再挂载 `OverlayEntries`

- [ ] **Step 1: 写入详情页接线的失败测试**

在 `App.test.tsx` 的详情 API mock 返回一个窗口内 `overlay.entries`，并增加断言：

```tsx
expect(await screen.findByTestId("timeline-reservation-row")).toBeInTheDocument();
expect(screen.getByTestId("timeline-reservation-0")).toHaveTextContent("alice");
expect(screen.queryByTestId("overlay-entries")).not.toBeInTheDocument();
```

- [ ] **Step 2: 运行测试并确认旧页面仍显示明细且轨道缺失**

Run: `cd frontend && npm test -- --run src/App.test.tsx`

Expected: FAIL，`timeline-reservation-row` 不存在或 `overlay-entries` 仍存在。

- [ ] **Step 3: 完成页面接线**

从 `HostDetailPage.tsx` 删除：

```tsx
import { OverlayEntries } from "../components/OverlayEntries";
```

将时间线调用更新为：

```tsx
<StateTimeline
  segments={q.data.timeline}
  buckets={q.data.buckets}
  window={win}
  onWindowChange={setWindow}
  overlayEntries={q.data.overlay?.entries}
/>
```

并删除 `<OverlayEntries overlay={q.data.overlay} />`。

- [ ] **Step 4: 运行详情页和全部前端测试**

Run: `cd frontend && npm test -- --run src/App.test.tsx`

Expected: PASS。

Run: `cd frontend && npm test -- --run`

Expected: 全部 PASS，无 React warning 或未处理异常。

- [ ] **Step 5: 构建生产前端**

Run: `cd frontend && npm run build`

Expected: `tsc -b` 和 `vite build` 均成功，生成 `frontend/dist`。

- [ ] **Step 6: 提交详情页改动**

```bash
git add frontend/src/pages/HostDetailPage.tsx frontend/src/App.test.tsx
git commit -m "feat: show reservations only in timeline"
```

### Task 3: 部署与真实数据验证

**Files:**
- No source changes expected

**Interfaces:**
- Consumes: 已通过构建的前端和中控机现有 overlay provider
- Produces: 中控机上的四轨详情时间线

- [ ] **Step 1: 使用项目远端部署流程同步前端**

Run: `source ~/.bashrc && g dev && scripts/remote.sh sync-fe`

Expected: 前端构建、同步和远端 smoke 均成功。

- [ ] **Step 2: 打开 SSH tunnel 并验证真实详情页**

验证包含真实预订的主机详情页，确认：预订轨道位于最上方；姓名居中；没有“进行中”；没有下方预订列表；切换 `24h / 7d / 30d` 后区间正确裁剪；console 和请求无错误。

- [ ] **Step 3: 记录验证证据**

保存桌面端和 390px 移动端截图，并记录页面错误、console error、request failure 数量，只有均为 0 才宣告完成。
