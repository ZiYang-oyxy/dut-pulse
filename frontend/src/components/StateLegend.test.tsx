import { describe, it, expect } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { StateLegend } from "./StateLegend";

function setup() {
  return render(
    <MemoryRouter>
      <StateLegend />
    </MemoryRouter>,
  );
}

describe("StateLegend", () => {
  it("toggles popover on button click", () => {
    setup();
    expect(screen.queryByTestId("state-legend-popover")).toBeNull();
    fireEvent.click(screen.getByTestId("state-legend-toggle"));
    expect(screen.getByTestId("state-legend-popover")).toBeInTheDocument();
  });

  it("renders all 5 states + stale row", () => {
    setup();
    fireEvent.click(screen.getByTestId("state-legend-toggle"));
    ["BUSY", "OCCUPIED", "IDLE_R", "FREE", "UNREACH"].forEach((s) => {
      expect(screen.getByTestId(`legend-row-${s}`)).toBeInTheDocument();
    });
    expect(screen.getByTestId("legend-row-STALE")).toBeInTheDocument();
  });

  it("logic link points to /about#logic", () => {
    setup();
    fireEvent.click(screen.getByTestId("state-legend-toggle"));
    expect(screen.getByTestId("legend-logic-link")).toHaveAttribute("href", "/about#logic");
  });

  it("closes on Escape", () => {
    setup();
    fireEvent.click(screen.getByTestId("state-legend-toggle"));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByTestId("state-legend-popover")).toBeNull();
  });
});
