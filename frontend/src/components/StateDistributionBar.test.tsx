import { render, screen } from "@testing-library/react";
import { StateDistributionBar } from "./StateDistributionBar";

test("renders 5 segs from summary", () => {
  render(
    <StateDistributionBar
      summary={{
        host_count: 10,
        busy_pct: 10,
        occupancy_pct: 30, // → occOnly = 20
        waste_pct: 25,     // → idleR = 5
        online_pct: 85,    // → free = 50, offline = 15
      }}
    />,
  );
  expect(screen.getByTestId("state-distribution-bar")).toBeInTheDocument();
  // 五段都应存在
  for (const k of ["BUSY", "OCCUPIED", "IDLE_R", "FREE", "OFFLINE"]) {
    expect(screen.getByTestId(`seg-${k}`)).toBeInTheDocument();
  }
  // 大段(>=4%)显示文字
  const bar = screen.getByTestId("state-distribution-bar");
  expect(bar).toHaveTextContent("50.0%"); // FREE
  expect(bar).toHaveTextContent("20.0%"); // OCCUPIED
});

test("没有 summary 时不抛", () => {
  render(<StateDistributionBar />);
  expect(screen.getByTestId("state-distribution-bar")).toBeInTheDocument();
});

test("loading 显示占位", () => {
  render(<StateDistributionBar loading />);
  expect(screen.getByTestId("state-distribution-bar")).toHaveTextContent("加载中");
});
