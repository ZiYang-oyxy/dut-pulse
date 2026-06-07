import { render, screen } from "@testing-library/react";
import { CalendarHeatmap } from "./CalendarHeatmap";
import type { InsightsDailyPoint } from "../types";

function pt(date: string, occ: number | null = 50): InsightsDailyPoint {
  return {
    date,
    busy_pct: occ === null ? null : occ * 0.4,
    occupancy_pct: occ,
    waste_pct: occ === null ? null : occ * 0.3,
    online_pct: 95,
    sample_count: 100,
  };
}

test("空数据展示无数据提示", () => {
  render(<CalendarHeatmap days={[]} />);
  expect(screen.getByTestId("calendar-heatmap")).toHaveTextContent("没有日聚合数据");
});

test("loading 时显示加载", () => {
  render(<CalendarHeatmap days={[]} loading />);
  expect(screen.getByTestId("calendar-heatmap")).toHaveTextContent("加载中");
});

test("一周数据渲染 7 天网格(单周)", () => {
  // 2026-06-01 (Mon) → 2026-06-07 (Sun)
  const days = [
    pt("2026-06-01", 30),
    pt("2026-06-02", 40),
    pt("2026-06-03", 50),
    pt("2026-06-04", 60),
    pt("2026-06-05", 70),
    pt("2026-06-06", 80),
    pt("2026-06-07", 90),
  ];
  render(<CalendarHeatmap days={days} />);
  // 周一在 [0][0]
  const monCell = screen.getByTestId("cal-cell-0-0");
  expect(monCell).toHaveAttribute("title", expect.stringContaining("2026-06-01"));
  expect(monCell).toHaveAttribute("title", expect.stringContaining("30.0%"));
  // 周日在 [0][6]
  const sunCell = screen.getByTestId("cal-cell-0-6");
  expect(sunCell).toHaveAttribute("title", expect.stringContaining("2026-06-07"));
});

test("跨周时建出多个 weekIdx", () => {
  // 2026-06-01 (Mon) → 2026-06-15 (Mon next next) — 跨 3 周
  const days: InsightsDailyPoint[] = [];
  for (let i = 0; i < 15; i++) {
    const d = new Date(Date.UTC(2026, 5, 1 + i));
    const yyyy = d.getUTCFullYear();
    const mm = String(d.getUTCMonth() + 1).padStart(2, "0");
    const dd = String(d.getUTCDate()).padStart(2, "0");
    days.push(pt(`${yyyy}-${mm}-${dd}`, 50));
  }
  render(<CalendarHeatmap days={days} />);
  // 至少有 3 个 weekIdx (0,1,2)
  expect(screen.getByTestId("cal-cell-0-0")).toBeInTheDocument();
  expect(screen.getByTestId("cal-cell-1-0")).toBeInTheDocument();
  expect(screen.getByTestId("cal-cell-2-0")).toBeInTheDocument();
});
