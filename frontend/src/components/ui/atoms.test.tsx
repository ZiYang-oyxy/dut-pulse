import { fireEvent, render, screen } from "@testing-library/react";
import { RefreshCw } from "lucide-react";
import { Button } from "./Button";
import { SegmentedControl } from "./SegmentedControl";

describe("Button", () => {
  it("renders primary variant with text", () => {
    render(<Button>立即采样</Button>);
    expect(screen.getByRole("button")).toHaveTextContent("立即采样");
  });

  it("renders icon when icon prop given", () => {
    render(<Button icon={RefreshCw}>立即采样</Button>);
    expect(screen.getByTestId("btn-icon")).toBeInTheDocument();
  });

  it("loading sets disabled and swaps icon to spinner", () => {
    render(<Button icon={RefreshCw} loading>采样中…</Button>);
    const btn = screen.getByRole("button");
    expect(btn).toBeDisabled();
    expect(btn).toHaveAttribute("data-loading", "true");
  });

  it("secondary variant uses transparent bg classes", () => {
    render(<Button variant="secondary">取消</Button>);
    expect(screen.getByRole("button").className).toContain("bg-transparent");
  });

  it("size=icon hides children text", () => {
    render(<Button size="icon" icon={RefreshCw} aria-label="刷新">隐藏</Button>);
    const btn = screen.getByRole("button", { name: "刷新" });
    expect(btn).not.toHaveTextContent("隐藏");
  });
});

describe("SegmentedControl", () => {
  const opts = [
    { value: "24h", label: "24h" },
    { value: "7d", label: "7d" },
    { value: "30d", label: "30d" },
  ] as const;

  it("renders all options and marks the selected one", () => {
    const onChange = vi.fn();
    render(
      <SegmentedControl
        value="7d"
        options={opts}
        onChange={onChange}
        data-testid="seg"
        optionTestId={(v) => `seg-${v}`}
      />,
    );
    expect(screen.getByTestId("seg-7d")).toHaveAttribute("data-selected", "true");
    expect(screen.getByTestId("seg-24h")).toHaveAttribute("data-selected", "false");
  });

  it("click triggers onChange with new value", () => {
    const onChange = vi.fn();
    render(
      <SegmentedControl
        value="7d"
        options={opts}
        onChange={onChange}
        optionTestId={(v) => `seg-${v}`}
      />,
    );
    fireEvent.click(screen.getByTestId("seg-30d"));
    expect(onChange).toHaveBeenCalledWith("30d");
  });

  it("ArrowRight from selected option moves to next", () => {
    const onChange = vi.fn();
    render(
      <SegmentedControl
        value="7d"
        options={opts}
        onChange={onChange}
        optionTestId={(v) => `seg-${v}`}
      />,
    );
    const cur = screen.getByTestId("seg-7d");
    cur.focus();
    fireEvent.keyDown(cur, { key: "ArrowRight" });
    expect(onChange).toHaveBeenCalledWith("30d");
  });
});
