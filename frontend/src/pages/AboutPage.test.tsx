import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import AboutPage from "./AboutPage";

function setup() {
  return render(
    <MemoryRouter>
      <AboutPage />
    </MemoryRouter>,
  );
}

describe("AboutPage", () => {
  it("renders the page with legend, flow, formula and settings link", () => {
    setup();
    expect(screen.getByTestId("page-about")).toBeInTheDocument();
    expect(screen.getByText(/6 个状态之一/)).toBeInTheDocument();
    expect(screen.getByTestId("about-legend")).toBeInTheDocument();
    expect(screen.getByTestId("about-logic")).toBeInTheDocument();
    expect(screen.getByTestId("state-decision-flow")).toBeInTheDocument();
    expect(screen.getByTestId("about-load-formula")).toHaveTextContent(
      "load_5m ≥ max(load_busy_min, load_busy_thr × nproc)",
    );
    expect(screen.getByTestId("about-settings-link")).toHaveAttribute("href", "/settings");
  });

  it("renders all 6 legend rows", () => {
    setup();
    ["BUSY", "OCCUPIED", "IDLE_R", "FREE", "UNREACH", "AUTHFAIL"].forEach((s) => {
      expect(screen.getByTestId(`about-legend-row-${s}`)).toBeInTheDocument();
    });
    expect(screen.getByTestId("about-legend-row-STALE")).toBeInTheDocument();
  });
});
