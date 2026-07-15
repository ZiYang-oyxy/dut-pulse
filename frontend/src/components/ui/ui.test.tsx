import { fireEvent, render, screen } from "@testing-library/react";
import { ErrorBanner } from "./ErrorBanner";
import { Heatbar } from "./Heatbar";
import { FreqBar } from "./FreqBar";
import { KpiCard } from "./KpiCard";
import { StateBadge } from "./StateBadge";
import { EnergyBars } from "./EnergyBars";

describe("StateBadge", () => {
  it("renders BUSY label with dot and data-state", () => {
    render(<StateBadge state="BUSY" />);
    const el = screen.getByTestId("state-badge");
    expect(el).toHaveTextContent("占用");
    expect(el).toHaveAttribute("data-state", "BUSY");
    expect(el).toHaveAttribute("data-stale", "false");
  });

  it("renders Chinese label for IDLE_R", () => {
    render(<StateBadge state="IDLE_R" />);
    expect(screen.getByTestId("state-badge")).toHaveTextContent("空跑");
  });

  it("appends ·沉寂 when stale", () => {
    render(<StateBadge state="FREE" stale />);
    expect(screen.getByTestId("state-badge")).toHaveTextContent("·沉寂");
  });

  it("marks stale via data-stale and dashed border class", () => {
    render(<StateBadge state="FREE" stale />);
    const el = screen.getByTestId("state-badge");
    expect(el).toHaveAttribute("data-stale", "true");
    expect(el.className).toContain("!border-dashed");
    expect(el).toHaveTextContent("·沉寂");
  });

  it("renders overlay marker with tooltip when marker=true", () => {
    render(
      <StateBadge
        state="FREE"
        overlay={{ marker: true, marker_label: "alice", marker_tooltip: "proj" }}
      />,
    );
    const marker = screen.getByTestId("overlay-marker");
    expect(marker).toBeInTheDocument();
    expect(marker.getAttribute("title")).toBe("alice · proj");
    expect(marker.getAttribute("aria-label")).toBe("alice · proj");
    expect(marker).toHaveTextContent("预约");
  });

  it("overlay marker falls back to 已预约 when no label", () => {
    render(<StateBadge state="FREE" overlay={{ marker: true }} />);
    expect(screen.getByTestId("overlay-marker").getAttribute("title")).toBe("已预约");
  });

  it("renders no overlay marker when marker=false", () => {
    render(<StateBadge state="FREE" overlay={{ marker: false }} />);
    expect(screen.queryByTestId("overlay-marker")).toBeNull();
  });

  it("renders no overlay marker when overlay absent", () => {
    render(<StateBadge state="FREE" />);
    expect(screen.queryByTestId("overlay-marker")).toBeNull();
  });
});

describe("Heatbar", () => {
  it("renders one cell per bucket with state class", () => {
    render(<Heatbar buckets={["FREE", "BUSY", "NONE"]} />);
    const bar = screen.getByTestId("heatbar");
    expect(bar).toHaveAttribute("data-len", "3");
    expect(screen.getByTestId("heatbar-cell-0").className).toContain("bg-state-free");
    expect(screen.getByTestId("heatbar-cell-1").className).toContain("bg-state-busy");
    expect(screen.getByTestId("heatbar-cell-2").className).toContain("bg-border");
  });

  it("has accessible role and label", () => {
    render(<Heatbar buckets={["FREE"]} ariaLabel="custom" />);
    expect(screen.getByRole("img", { name: "custom" })).toBeInTheDocument();
  });

  // 事件委托回归：mouseOver 单个 cell 应冒泡到容器，按 data-idx 解析出
  // 原始索引(含前导 NONE 的 skipped 偏移)与状态,而非逐 cell 闭包。
  it("delegates hover via container, resolving idx (incl. skipped) and state", () => {
    const onCellEnter = vi.fn();
    render(<Heatbar buckets={["NONE", "NONE", "BUSY", "FREE"]} onCellEnter={onCellEnter} />);
    // firstReal=2 → skipped=2;首个可见 cell 的 data-idx 应为 2(BUSY)。
    fireEvent.mouseOver(screen.getByTestId("heatbar-cell-2"));
    expect(onCellEnter).toHaveBeenCalledTimes(1);
    const [, idx, state] = onCellEnter.mock.calls[0];
    expect(idx).toBe(2);
    expect(state).toBe("BUSY");
  });
});

describe("FreqBar", () => {
  it("renders one cell per count with data-count", () => {
    render(<FreqBar counts={[0, 3, 7]} />);
    expect(screen.getByTestId("freqbar")).toHaveAttribute("data-len", "3");
    expect(screen.getByTestId("freqbar-cell-1")).toHaveAttribute("data-count", "3");
  });

  it("delegates hover via container, resolving idx and count", () => {
    const onCellEnter = vi.fn();
    render(<FreqBar counts={[0, 5, 2]} onCellEnter={onCellEnter} />);
    fireEvent.mouseOver(screen.getByTestId("freqbar-cell-1"));
    expect(onCellEnter).toHaveBeenCalledTimes(1);
    const [, idx, count] = onCellEnter.mock.calls[0];
    expect(idx).toBe(1);
    expect(count).toBe(5);
  });
});

describe("EnergyBars", () => {
  // 回归:fill 背景色过去以动态拼接的 Tailwind class(bg-state-busy 等)给出,
  // 被 Tailwind 静态扫描漏掉 → 实际渲染 transparent,柱子高度对却不可见。
  // 现改为 inline style 走 var(--state-*),此处断言 fill 带非空 background 与高度。
  it("renders fill with inline background and height, not a dynamic class", () => {
    render(<EnergyBars cpu={10} mem={39} disk={73} testId="res-x" />);
    const disk = screen.getByTestId("res-x-disk-fill");
    expect(disk.style.height).toBe("73%");
    expect(disk.style.background).not.toBe("");
    // 不再依赖会被 Tailwind 漏扫的动态类名
    expect(disk.className).not.toContain("bg-state");
  });

  it("maps level to the right background var (danger=busy, warn=occupied)", () => {
    render(<EnergyBars cpu={null} mem={95} disk={85} testId="res-y" />);
    // mem=95 ≥ 92 → danger → state-busy;disk=85 ∈ [80,90) → warn → state-occupied
    expect(screen.getByTestId("res-y-mem-fill").style.background).toContain("--state-busy");
    expect(screen.getByTestId("res-y-disk-fill").style.background).toContain("--state-occupied");
  });

  it("clamps null value to zero height", () => {
    render(<EnergyBars cpu={null} mem={50} disk={50} testId="res-z" />);
    expect(screen.getByTestId("res-z-cpu-fill").style.height).toBe("0%");
  });
});

describe("KpiCard", () => {
  it("renders label/value/hint", () => {
    render(<KpiCard label="Load" value="0.12" hint="ratio" />);
    expect(screen.getByText("Load")).toBeInTheDocument();
    expect(screen.getByText("0.12")).toBeInTheDocument();
    expect(screen.getByText("ratio")).toBeInTheDocument();
  });

  it("accent='danger' applies state-busy text class to value", () => {
    render(<KpiCard label="Disk" value="92%" accent="danger" />);
    const card = screen.getByTestId("kpi-card");
    expect(card).toHaveAttribute("data-accent", "danger");
    const value = screen.getByText("92%");
    expect(value.className).toContain("text-state-busy");
  });
});

describe("ErrorBanner", () => {
  it("renders alert when message present", () => {
    render(<ErrorBanner message="oops" />);
    expect(screen.getByRole("alert")).toHaveTextContent("oops");
  });

  it("renders nothing when null", () => {
    const { container } = render(<ErrorBanner message={null} />);
    expect(container.firstChild).toBeNull();
  });

  it("renders retry button only when onRetry provided", () => {
    const onRetry = vi.fn();
    const { rerender } = render(<ErrorBanner message="oops" />);
    expect(screen.queryByTestId("error-retry")).toBeNull();
    rerender(<ErrorBanner message="oops" onRetry={onRetry} />);
    fireEvent.click(screen.getByTestId("error-retry"));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});
