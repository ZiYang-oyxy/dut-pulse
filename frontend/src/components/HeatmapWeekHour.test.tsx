import { render, screen } from "@testing-library/react";
import { HeatmapWeekHour } from "./HeatmapWeekHour";

test("renders 7x24 cells regardless of input", () => {
  render(
    <HeatmapWeekHour
      tz="Asia/Shanghai"
      cells={[{ dow: 1, hour: 0, occupancy_pct: 50.0, sample_count: 10 }]}
    />,
  );
  // 7 行 × 24 列 = 168 cells
  for (let dow = 1; dow <= 7; dow++) {
    for (let h = 0; h < 24; h++) {
      expect(screen.getByTestId(`cell-${dow}-${h}`)).toBeInTheDocument();
    }
  }
});

test("empty cells show 无数据 in title", () => {
  render(<HeatmapWeekHour tz="UTC" cells={[]} />);
  expect(screen.getByTestId("cell-3-12")).toHaveAttribute(
    "title",
    expect.stringContaining("无数据"),
  );
});

test("known cell shows occupancy in title", () => {
  render(
    <HeatmapWeekHour
      tz="UTC"
      cells={[{ dow: 2, hour: 9, occupancy_pct: 73.5, sample_count: 50 }]}
    />,
  );
  expect(screen.getByTestId("cell-2-9").getAttribute("title")).toMatch(/73\.5%/);
});
