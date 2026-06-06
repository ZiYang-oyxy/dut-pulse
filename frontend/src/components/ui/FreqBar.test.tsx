import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { FreqBar } from "./FreqBar";

describe("FreqBar", () => {
  it("variant='login' (默认) 用红色色阶", () => {
    render(<FreqBar counts={[0, 1, 2]} />);
    const cells = screen.getAllByTestId(/freqbar-cell-/);
    expect(cells).toHaveLength(3);
    expect(cells[1].style.backgroundColor).toMatch(/rgba\(255,\s*85,\s*119/);
  });

  it("variant='reboot' 用蓝色色阶", () => {
    render(<FreqBar counts={[0, 1, 2]} variant="reboot" />);
    const cells = screen.getAllByTestId(/freqbar-cell-/);
    expect(cells[1].style.backgroundColor).toMatch(/rgba\(59,\s*130,\s*246/);
  });

  it("count=0 透明,不显示底色", () => {
    render(<FreqBar counts={[0]} variant="reboot" />);
    const cell = screen.getByTestId("freqbar-cell-0");
    // jsdom may return "" or "transparent" for the transparent keyword
    const bg = cell.style.backgroundColor;
    expect(bg === "" || bg === "transparent").toBe(true);
  });

  it("variant='reboot' 默认 aria-label = 'reboot frequency'", () => {
    render(<FreqBar counts={[1]} variant="reboot" />);
    expect(screen.getByRole("img", { name: "reboot frequency" })).toBeInTheDocument();
  });

  it("variant='login' 默认 aria-label = 'login frequency'", () => {
    render(<FreqBar counts={[1]} />);
    expect(screen.getByRole("img", { name: "login frequency" })).toBeInTheDocument();
  });

  it("自定义 ariaLabel 覆盖默认值", () => {
    render(<FreqBar counts={[1]} variant="reboot" ariaLabel="custom label" />);
    expect(screen.getByRole("img", { name: "custom label" })).toBeInTheDocument();
  });
});
