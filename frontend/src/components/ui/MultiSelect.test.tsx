import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { MultiSelect } from "./MultiSelect";

const OPTS = [
  { value: "cuda12", label: "cuda12" },
  { value: "v100", label: "v100" },
  { value: "amd-mi300", label: "amd-mi300" },
];

function Harness({ initial = [] as string[] }) {
  const [v, setV] = useState<string[]>(initial);
  return (
    <MultiSelect
      ariaLabel="tags"
      value={v}
      options={OPTS}
      onChange={setV}
      placeholder="标签"
    />
  );
}

describe("MultiSelect", () => {
  it("默认显示 placeholder", () => {
    render(<Harness />);
    expect(screen.getByTestId("multi-select-trigger").textContent).toContain("标签");
  });

  it("点击触发按钮展开 + 显示搜索框", () => {
    render(<Harness />);
    fireEvent.click(screen.getByTestId("multi-select-trigger"));
    expect(screen.getByTestId("multi-select-search")).toBeInTheDocument();
  });

  it("点选一项后触发 onChange,trigger 文本切换为 label", () => {
    render(<Harness />);
    fireEvent.click(screen.getByTestId("multi-select-trigger"));
    fireEvent.click(screen.getByTestId("multi-select-option-cuda12"));
    expect(screen.getByTestId("multi-select-trigger").textContent).toContain("cuda12");
  });

  it("两项已选显示「已选 2 个」", () => {
    render(<Harness initial={["cuda12", "v100"]} />);
    expect(screen.getByTestId("multi-select-trigger").textContent).toMatch(/2/);
  });

  it("搜索词过滤选项", () => {
    render(<Harness />);
    fireEvent.click(screen.getByTestId("multi-select-trigger"));
    fireEvent.change(screen.getByTestId("multi-select-search"), {
      target: { value: "amd" },
    });
    expect(screen.queryByTestId("multi-select-option-cuda12")).toBeNull();
    expect(screen.getByTestId("multi-select-option-amd-mi300")).toBeInTheDocument();
  });

  it("X 按钮清空 value", () => {
    render(<Harness initial={["cuda12"]} />);
    fireEvent.click(screen.getByTestId("multi-select-clear"));
    expect(screen.getByTestId("multi-select-trigger").textContent).toContain("标签");
  });

  it("点击「全部」按钮清空 value 并关闭面板", () => {
    render(<Harness initial={["cuda12"]} />);
    fireEvent.click(screen.getByTestId("multi-select-trigger"));
    fireEvent.click(screen.getByTestId("multi-select-all"));
    // panel closed → search no longer visible
    expect(screen.queryByTestId("multi-select-search")).toBeNull();
    // value cleared → trigger shows placeholder
    expect(screen.getByTestId("multi-select-trigger").textContent).toContain("标签");
  });

  it("Esc 关闭", () => {
    render(<Harness />);
    fireEvent.click(screen.getByTestId("multi-select-trigger"));
    expect(screen.getByTestId("multi-select-search")).toBeInTheDocument();
    fireEvent.keyDown(screen.getByTestId("multi-select-trigger").parentElement!, {
      key: "Escape",
    });
    expect(screen.queryByTestId("multi-select-search")).toBeNull();
  });

  it("disabled 时点击无反应", () => {
    render(
      <MultiSelect
        ariaLabel="tags"
        value={[]}
        options={OPTS}
        onChange={() => {}}
        placeholder="x"
        disabled
      />,
    );
    fireEvent.click(screen.getByTestId("multi-select-trigger"));
    expect(screen.queryByTestId("multi-select-search")).toBeNull();
  });
});
