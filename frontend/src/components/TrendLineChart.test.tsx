import { render, screen } from "@testing-library/react";
import { TrendLineChart } from "./TrendLineChart";
import type { InsightsDailyPoint } from "../types";

function pt(date: string, occ: number | null): InsightsDailyPoint {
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
  render(<TrendLineChart days={[]} />);
  expect(screen.getByTestId("trend-line-chart")).toHaveTextContent("没有日聚合数据");
});

test("loading 显示加载", () => {
  render(<TrendLineChart loading />);
  expect(screen.getByTestId("trend-line-chart")).toHaveTextContent("加载中");
});

test("数据存在则渲染 svg + 三条 path", () => {
  const days = [
    pt("2026-06-01", 30),
    pt("2026-06-02", 50),
    pt("2026-06-03", 40),
  ];
  render(<TrendLineChart days={days} />);
  const svg = screen.getByTestId("trend-svg");
  expect(svg).toBeInTheDocument();
  // 三条系列 path
  const paths = svg.querySelectorAll("path");
  expect(paths.length).toBe(3);
  // y 轴 0/25/50/75/100% 五条网格 + 四个文字
  expect(svg).toHaveTextContent("100%");
  expect(svg).toHaveTextContent("0%");
});
