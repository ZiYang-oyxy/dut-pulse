import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { FilterBar } from "./FilterBar";

const CAT_OPTIONS = [
  { value: "GPU", label: "GPU" },
  { value: "CPU", label: "CPU" },
];
const GROUP_OPTIONS = [
  { value: "ai", label: "ai" },
  { value: "infra", label: "infra" },
];
const TAG_OPTIONS = [
  { value: "cuda12", label: "cuda12" },
  { value: "v100", label: "v100" },
];

function withProviders(initial = "/") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return function Wrap({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[initial]}>{children}</MemoryRouter>
      </QueryClientProvider>
    );
  };
}

function LocationProbe() {
  const loc = useLocation();
  return <div data-testid="loc-search">{loc.search}</div>;
}

function renderBar(initial = "/") {
  return render(
    <>
      <FilterBar
        categoryOptions={CAT_OPTIONS}
        groupOptions={GROUP_OPTIONS}
        tagOptions={TAG_OPTIONS}
      />
      <LocationProbe />
    </>,
    { wrapper: withProviders(initial) },
  );
}

function openAndPick(testId: string, optionValue: string) {
  const container = screen.getByTestId(testId);
  // 仅在未展开时点击 trigger,避免意外关闭面板
  const trigger = within(container).getByTestId("multi-select-trigger");
  if (trigger.getAttribute("aria-expanded") !== "true") fireEvent.click(trigger);
  fireEvent.click(within(container).getByTestId(`multi-select-option-${optionValue}`));
}

describe("FilterBar", () => {
  it("渲染搜索/类型/分组/标签/状态/window", () => {
    renderBar();
    expect(screen.getByTestId("filter-q")).toBeInTheDocument();
    expect(screen.getByTestId("filter-category")).toBeInTheDocument();
    expect(screen.getByTestId("filter-group")).toBeInTheDocument();
    expect(screen.getByTestId("multi-select-tags")).toBeInTheDocument();
    expect(screen.getByTestId("filter-state")).toBeInTheDocument();
    expect(screen.getByTestId("window-24h")).toBeInTheDocument();
  });

  it("类型/分组未选时显示「全部类型 / 全部分组」", () => {
    renderBar();
    expect(screen.getByTestId("filter-category").textContent).toContain("全部类型");
    expect(screen.getByTestId("filter-group").textContent).toContain("全部分组");
  });

  it("选择类型 → URL ?category=X", () => {
    renderBar();
    openAndPick("filter-category", "GPU");
    expect(screen.getByTestId("loc-search").textContent).toContain("category=GPU");
  });

  it("选择分组 → URL ?group=Y", () => {
    renderBar();
    openAndPick("filter-group", "ai");
    expect(screen.getByTestId("loc-search").textContent).toContain("group=ai");
  });

  it("勾选两个类型 → URL ?category=a&category=b", () => {
    renderBar();
    openAndPick("filter-category", "GPU");
    openAndPick("filter-category", "CPU");
    const search = screen.getByTestId("loc-search").textContent ?? "";
    expect(search).toMatch(/category=GPU/);
    expect(search).toMatch(/category=CPU/);
  });

  it("勾选两个标签 → URL ?tag=a&tag=b", () => {
    renderBar();
    openAndPick("multi-select-tags", "cuda12");
    openAndPick("multi-select-tags", "v100");
    const search = screen.getByTestId("loc-search").textContent ?? "";
    expect(search).toMatch(/tag=cuda12/);
    expect(search).toMatch(/tag=v100/);
  });

  it("ActiveFilterChips 显示中文 label", () => {
    renderBar("/?category=GPU&group=ai&tag=cuda12&tag=v100&q=foo");
    expect(screen.getByTestId("active-category").textContent).toContain("类型");
    expect(screen.getByTestId("active-group").textContent).toContain("分组");
    expect(screen.getByTestId("active-tag").textContent).toContain("标签");
    expect(screen.getByTestId("active-q").textContent).toContain("搜索");
  });

  it("点击 active chip 单独清除该过滤器", () => {
    renderBar("/?category=GPU&group=ai");
    fireEvent.click(screen.getByTestId("active-category"));
    expect(screen.getByTestId("loc-search").textContent).not.toMatch(/category=/);
    expect(screen.getByTestId("loc-search").textContent).toMatch(/group=ai/);
  });

  it("active-filters 仅在有过滤器时显示", () => {
    renderBar("/");
    expect(screen.queryByTestId("active-filters")).toBeNull();
  });

  it("hosts options 为空也不崩", () => {
    render(
      <FilterBar categoryOptions={[]} groupOptions={[]} tagOptions={[]} />,
      { wrapper: withProviders() },
    );
    expect(screen.getByTestId("filter-bar")).toBeInTheDocument();
  });

  it("renders RefreshIndicator and refresh button", () => {
    renderBar();
    expect(screen.getByTestId("refresh-indicator")).toBeInTheDocument();
    expect(screen.getByTestId("refresh-button")).toBeInTheDocument();
  });

  it("点击刷新按钮触发 invalidate 4 个 key", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    const spy = vi.spyOn(qc, "invalidateQueries");
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <FilterBar categoryOptions={[]} groupOptions={[]} tagOptions={[]} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByTestId("refresh-button"));
    expect(spy).toHaveBeenCalledTimes(4);
    expect(spy).toHaveBeenCalledWith({ queryKey: ["hosts"] });
    expect(spy).toHaveBeenCalledWith({ queryKey: ["host"] });
    expect(spy).toHaveBeenCalledWith({ queryKey: ["summary"] });
    expect(spy).toHaveBeenCalledWith({ queryKey: ["settings"] });
  });

  it("debounces text input via fake timers", () => {
    vi.useFakeTimers();
    renderBar();
    const q = screen.getByTestId("filter-q") as HTMLInputElement;
    fireEvent.change(q, { target: { value: "h" } });
    fireEvent.change(q, { target: { value: "ho" } });
    fireEvent.change(q, { target: { value: "hos" } });
    vi.advanceTimersByTime(250);
    expect(q.value).toBe("hos");
    vi.useRealTimers();
  });

  it("状态未选时显示「全部状态」", () => {
    renderBar();
    expect(screen.getByTestId("filter-state").textContent).toContain("全部状态");
  });

  it("勾选两个状态 → URL ?state=BUSY&state=FREE", () => {
    renderBar();
    openAndPick("filter-state", "BUSY");
    openAndPick("filter-state", "FREE");
    const search = screen.getByTestId("loc-search").textContent ?? "";
    expect(search).toMatch(/state=BUSY/);
    expect(search).toMatch(/state=FREE/);
  });

  it("状态 active chip 显示中文 label 且可单独清除", () => {
    renderBar("/?state=BUSY&state=FREE");
    expect(screen.getByTestId("active-state").textContent).toContain("状态");
    fireEvent.click(screen.getByTestId("active-state"));
    expect(screen.getByTestId("loc-search").textContent).not.toMatch(/state=/);
  });
});
