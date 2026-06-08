import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { FilterBar } from "./FilterBar";
import { addTag, loadFilters, loadTagCatalog, saveFilters } from "../lib/localStore";

function createMemoryStorage(): Storage {
  const entries = new Map<string, string>();
  return {
    get length() {
      return entries.size;
    },
    clear() {
      entries.clear();
    },
    getItem(key: string) {
      return entries.get(key) ?? null;
    },
    key(index: number) {
      return Array.from(entries.keys())[index] ?? null;
    },
    removeItem(key: string) {
      entries.delete(key);
    },
    setItem(key: string, value: string) {
      entries.set(key, value);
    },
  };
}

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
        <MemoryRouter
          initialEntries={[initial]}
          future={{ v7_relativeSplatPath: true, v7_startTransition: true }}
        >
          {children}
        </MemoryRouter>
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
  beforeEach(() => {
    Object.defineProperty(window, "localStorage", {
      configurable: true,
      value: createMemoryStorage(),
    });
    vi.restoreAllMocks();
  });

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

  it("标签选项来自本地标签目录", () => {
    addTag("调试中");
    addTag("常用");

    renderBar();
    fireEvent.click(screen.getByRole("button", { name: "tags" }));

    expect(screen.getByText("调试中")).toBeInTheDocument();
    expect(screen.getByText("常用")).toBeInTheDocument();
    expect(screen.queryByText("cuda12")).toBeNull();
  });

  it("新建标签只写入本地目录, 不自动选中", () => {
    renderBar();
    fireEvent.click(screen.getByRole("button", { name: "tags" }));

    fireEvent.change(screen.getByRole("textbox", { name: "新建标签" }), {
      target: { value: "新标签" },
    });
    fireEvent.keyDown(screen.getByRole("textbox", { name: "新建标签" }), { key: "Enter" });

    expect(loadTagCatalog()).toContain("新标签");
    expect(loadFilters()?.localTags ?? []).toEqual([]);
  });

  it("勾选标签写入 filters.localTags 而不是 URL tag", () => {
    saveFilters({
      window: "24h",
      state: [],
      category: [],
      group: [],
      localTags: [],
    });
    addTag("调试中");

    renderBar();
    fireEvent.click(screen.getByRole("button", { name: "tags" }));
    fireEvent.click(screen.getByText("调试中"));

    expect(loadFilters()?.localTags).toEqual(["调试中"]);
    expect(screen.getByTestId("loc-search").textContent).not.toMatch(/tag=/);
  });

  it("本地标签保存使用当前 URL 过滤字段而不是过期 store", () => {
    saveFilters({
      window: "24h",
      state: ["FREE"],
      category: ["CPU"],
      group: ["infra"],
      q: "old",
      localTags: [],
    });
    addTag("调试中");

    renderBar("/?window=7d&state=BUSY&category=GPU&group=ai&q=now");
    fireEvent.click(screen.getByRole("button", { name: "tags" }));
    fireEvent.click(screen.getByText("调试中"));

    expect(loadFilters()).toMatchObject({
      window: "7d",
      state: ["BUSY"],
      category: ["GPU"],
      group: ["ai"],
      q: "now",
      localTags: ["调试中"],
    });
  });

  it("URL 写操作会移除旧 tag 参数", () => {
    renderBar("/?tag=backend&category=GPU");

    fireEvent.click(screen.getByTestId("active-category"));

    const search = screen.getByTestId("loc-search").textContent ?? "";
    expect(search).not.toMatch(/tag=backend/);
    expect(search).not.toMatch(/category=GPU/);
  });

  it("删除候选标签需要二次确认（内联），第二次点击才生效", () => {
    addTag("调试中");

    renderBar();
    fireEvent.click(screen.getByRole("button", { name: "tags" }));

    // 第一次点 ✕ → 进入"确认?"态,catalog 还在
    fireEvent.click(screen.getByTestId("tag-remove-调试中"));
    expect(loadTagCatalog()).toEqual(["调试中"]);
    expect(screen.getByTestId("tag-remove-调试中")).toHaveTextContent("确认");

    // 再点一次同一按钮 → 真删
    fireEvent.click(screen.getByTestId("tag-remove-调试中"));
    expect(loadTagCatalog()).toEqual([]);
  });

  it("已选本地标签显示 active chip, 清除写入 localTags 空数组", () => {
    addTag("调试中");
    saveFilters({
      window: "24h",
      state: [],
      category: [],
      group: [],
      localTags: ["调试中"],
    });

    renderBar();
    expect(screen.getByTestId("active-tag").textContent).toContain("调试中");

    fireEvent.click(screen.getByTestId("active-tag"));
    expect(loadFilters()?.localTags).toEqual([]);
  });

  it("清空全部同时清除 filters.localTags", () => {
    addTag("调试中");
    saveFilters({
      window: "24h",
      state: [],
      category: ["GPU"],
      group: [],
      localTags: ["调试中"],
    });

    renderBar("/?category=GPU");
    expect(screen.getByTestId("active-filters")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("filter-clear"));

    expect(loadFilters()?.localTags).toEqual([]);
  });

  it("URL tag 参数不会渲染为 active tag chip", () => {
    saveFilters({
      window: "24h",
      state: [],
      category: [],
      group: [],
      localTags: [],
    });

    renderBar("/?tag=backend");

    expect(screen.queryByTestId("active-tag")).toBeNull();
    expect(screen.queryByTestId("active-filters")).toBeNull();
  });

  it("清空全部清除 URL chips 并清空 filters.localTags", () => {
    addTag("调试中");
    saveFilters({
      window: "24h",
      state: [],
      category: ["GPU"],
      group: [],
      localTags: ["调试中"],
    });

    renderBar("/?category=GPU&q=foo");
    expect(screen.getByTestId("active-filters")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("filter-clear"));

    expect(loadFilters()?.localTags).toEqual([]);
    expect(screen.queryByTestId("active-filters")).toBeNull();
    expect(screen.getByTestId("loc-search").textContent).toBe("");
  });

  it("ActiveFilterChips 显示中文 label", () => {
    saveFilters({
      window: "24h",
      state: [],
      category: [],
      group: [],
      localTags: ["调试中"],
    });

    renderBar("/?category=GPU&group=ai&tag=cuda12&tag=v100&q=foo");
    expect(screen.getByTestId("active-category").textContent).toContain("类型");
    expect(screen.getByTestId("active-group").textContent).toContain("分组");
    expect(screen.getByTestId("active-tag").textContent).toContain("调试中");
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
        <MemoryRouter future={{ v7_relativeSplatPath: true, v7_startTransition: true }}>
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
    act(() => {
      vi.advanceTimersByTime(250);
    });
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
