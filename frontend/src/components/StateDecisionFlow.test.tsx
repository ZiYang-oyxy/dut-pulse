import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { StateDecisionFlow } from "./StateDecisionFlow";

describe("StateDecisionFlow", () => {
  it("renders the decision questions", () => {
    render(<StateDecisionFlow />);
    expect(screen.getByTestId("state-decision-flow")).toBeInTheDocument();
    expect(screen.getByText("登录被拒?")).toBeInTheDocument();
    expect(screen.getByText("SSH 可达?")).toBeInTheDocument();
    expect(screen.getByText("有人在用?")).toBeInTheDocument();
    expect(screen.getAllByText("负载高?").length).toBeGreaterThanOrEqual(2);
  });

  it("renders all 6 state leaves", () => {
    render(<StateDecisionFlow />);
    ["占用", "在用", "空跑", "空闲", "失联", "拒登"].forEach((label) => {
      expect(screen.getByText(label)).toBeInTheDocument();
    });
  });
});
