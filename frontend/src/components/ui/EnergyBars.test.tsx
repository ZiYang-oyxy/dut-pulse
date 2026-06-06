import { fireEvent, render, screen } from "@testing-library/react";
import { EnergyBars } from "./EnergyBars";

describe("EnergyBars", () => {
  it("渲染三根柱子,data-tip 给出中文占用率", () => {
    render(<EnergyBars cpu={45} mem={62} disk={30} testId="r-1" />);
    expect(screen.getByTestId("r-1-cpu").getAttribute("data-tip")).toBe("CPU 45%");
    expect(screen.getByTestId("r-1-mem").getAttribute("data-tip")).toBe("内存 62%");
    expect(screen.getByTestId("r-1-disk").getAttribute("data-tip")).toBe("磁盘 30%");
  });

  it("hover 柱子时弹出 tooltip,移开后隐藏", () => {
    render(<EnergyBars cpu={87} mem={1} disk={92} testId="r-h" />);
    const bar = screen.getByTestId("r-h-disk");
    fireEvent.mouseEnter(bar);
    expect(screen.getByRole("tooltip").textContent).toBe("磁盘 92%");
    fireEvent.mouseLeave(bar);
    expect(screen.queryByRole("tooltip")).toBeNull();
  });

  it("null 值 tip 用 — 占位,且条整体置灰", () => {
    render(<EnergyBars cpu={null} mem={50} disk={null} testId="r-2" />);
    expect(screen.getByTestId("r-2-cpu").getAttribute("data-tip")).toBe("CPU —");
    expect(screen.getByTestId("r-2-disk").getAttribute("data-tip")).toBe("磁盘 —");
    expect(screen.getByTestId("r-2-cpu").getAttribute("data-level")).toBe("ok");
  });

  it("阈值染色:CPU 95 → danger", () => {
    render(<EnergyBars cpu={95} mem={50} disk={20} testId="r-3" />);
    expect(screen.getByTestId("r-3-cpu").getAttribute("data-level")).toBe("danger");
    expect(screen.getByTestId("r-3-mem").getAttribute("data-level")).toBe("ok");
    expect(screen.getByTestId("r-3-disk").getAttribute("data-level")).toBe("ok");
  });

  it("阈值染色:磁盘 85 → warn(磁盘阈值 80/90)", () => {
    render(<EnergyBars cpu={10} mem={10} disk={85} testId="r-4" />);
    expect(screen.getByTestId("r-4-disk").getAttribute("data-level")).toBe("warn");
  });

  it("百分比转高度(填充百分比 = 值)", () => {
    render(<EnergyBars cpu={50} mem={0} disk={100} testId="r-5" />);
    const cpuFill = screen.getByTestId("r-5-cpu-fill");
    expect(cpuFill.style.height).toBe("50%");
    const memFill = screen.getByTestId("r-5-mem-fill");
    expect(memFill.style.height).toBe("0%");
    const diskFill = screen.getByTestId("r-5-disk-fill");
    expect(diskFill.style.height).toBe("100%");
  });
});
