import { render, screen } from "@testing-library/react";
import { DecisionPanel } from "./DecisionPanel";

describe("DecisionPanel", () => {
  it("renders nothing when reasons empty", () => {
    const { container } = render(<DecisionPanel reasons={[]} state="FREE" />);
    expect(container.firstChild).toBeNull();
  });

  it("promotes the → STATE reason to the conclusion card and removes it from the list", () => {
    render(
      <DecisionPanel
        state="OCCUPIED"
        reasons={[
          "1 tmux/screen session(s) active",
          "2 pts user(s) but min_idle=9000s > 30m → treated as no one",
          "load_5m=0.38 < max(4.0,0.1×190)=19.0 → OCCUPIED",
        ]}
      />,
    );
    const panel = screen.getByTestId("decision-panel");
    expect(panel).toHaveTextContent("有人在用但负载不高");
    expect(panel).toHaveTextContent("检测到有人在用");
    expect(panel).toHaveTextContent("19");
    const ul = panel.querySelector("ul")!;
    expect(ul.querySelectorAll("li")).toHaveLength(2);
    expect(ul.textContent ?? "").not.toContain("→ OCCUPIED");
    expect(ul).toHaveTextContent("1 个 tmux/screen 会话活跃");
    expect(ul).toHaveTextContent("视为无人");
  });

  it("renders unmatched reasons as italic raw text", () => {
    render(
      <DecisionPanel
        state="BUSY"
        reasons={[
          "weird new format X-42",
          "load_5m=3.20 ≥ max(4.0,0.1×32)=4.0 → BUSY",
        ]}
      />,
    );
    const panel = screen.getByTestId("decision-panel");
    const items = panel.querySelectorAll("ul li");
    expect(items).toHaveLength(1);
    const span = items[0].querySelector("span:last-child")!;
    expect(span.className).toMatch(/italic/);
    expect(span).toHaveTextContent("weird new format X-42");
  });

  // 回归:结论卡左边框 + 状态 chip 背景过去用动态拼接的 Tailwind class
  // (border-l-state-* / bg-state-*),border-l-state-* 全 src 仅此处映射出现 →
  // Tailwind 静态扫描漏掉 → 左侧状态色边框恒失效。现改 inline style 走 var(--state-*)。
  it("colors border + chip via inline var(--state-*), not a dynamic class", () => {
    render(
      <DecisionPanel
        state="OCCUPIED"
        reasons={["load_5m=0.38 < max(4.0,0.1×190)=19.0 → OCCUPIED"]}
      />,
    );
    const card = screen.getByTestId("decision-panel").firstElementChild as HTMLElement;
    expect(card.style.borderLeftColor).toBe("var(--state-occupied)");
    expect(card.className).not.toContain("border-l-state");
    const chip = card.querySelector("span") as HTMLElement;
    expect(chip.style.background).toBe("var(--state-occupied)");
    expect(chip.className).not.toContain("bg-state");
  });

  it("falls back when there is no result reason", () => {
    render(
      <DecisionPanel
        state="FREE"
        reasons={["1 tmux/screen session(s) active"]}
      />,
    );
    const panel = screen.getByTestId("decision-panel");
    expect(panel).toHaveTextContent("空闲");
    expect(panel).toHaveTextContent("无可用判定细节");
  });

  it("uses the last result when reasons contain multiple → STATE rows, keeping earlier ones in the list as italic raw text", () => {
    render(
      <DecisionPanel
        state="BUSY"
        reasons={[
          "no login for 9d ≥ 7d → STALE",
          "load_5m=3.20 ≥ max(4.0,0.1×32)=4.0 → BUSY",
        ]}
      />,
    );
    const panel = screen.getByTestId("decision-panel");
    // 结论卡用最后一条 BUSY 行
    expect(panel).toHaveTextContent("有人正在跑高负载");
    // 证据列表只剩前面那条 STALE result,以 → 前缀 + italic 渲染
    const items = panel.querySelectorAll("ul li");
    expect(items).toHaveLength(1);
    const span = items[0].querySelector("span:last-child")!;
    expect(span.className).toMatch(/italic/);
    expect(span).toHaveTextContent("no login for 9d ≥ 7d → STALE");
  });
});
