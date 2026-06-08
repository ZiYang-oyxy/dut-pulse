import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach, vi } from "vitest";
import type { HostInfo } from "../types";
import { HostHeader } from "./HostHeader";
import { ToastProvider } from "./ui/Toast";

function makeHost(over: Partial<HostInfo> = {}): HostInfo {
  return {
    id: 1,
    hostname: "h1",
    ssh_target: "root@1.1.1.1",
    category: null,
    group: null,
    tags: [],
    enabled: true,
    notes: null,
    state: "FREE",
    stale: false,
    ...over,
  };
}

function withQuery(children: ReactNode) {
  const c = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={c}>
      <ToastProvider>{children}</ToastProvider>
    </QueryClientProvider>
  );
}

describe("HostHeader", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("三字段全空 → meta 行仍渲染（保留编辑标签入口），但不含 chip", () => {
    render(withQuery(<HostHeader host={makeHost()} />));
    const meta = screen.getByTestId("host-header-meta");
    // 编辑入口始终在
    expect(screen.getByTestId("tag-edit-1")).toBeInTheDocument();
    // 没有 chip 文本
    expect(meta.textContent).not.toMatch(/类型|分组|#/);
  });

  it("有 category 时 chip 渲染", () => {
    render(withQuery(<HostHeader host={makeHost({ category: "GPU" })} />));
    const meta = screen.getByTestId("host-header-meta");
    expect(meta.textContent).toContain("类型");
    expect(meta.textContent).toContain("GPU");
  });

  it("有 group 时 chip 渲染", () => {
    render(withQuery(<HostHeader host={makeHost({ group: "AI组" })} />));
    expect(screen.getByTestId("host-header-meta").textContent).toContain("分组");
    expect(screen.getByTestId("host-header-meta").textContent).toContain("AI组");
  });

  it("tags 渲染 #tag", () => {
    render(withQuery(<HostHeader host={makeHost({ tags: ["cuda12", "v100"] })} />));
    const meta = screen.getByTestId("host-header-meta");
    expect(meta.textContent).toContain("#cuda12");
    expect(meta.textContent).toContain("#v100");
  });

  it("三字段都有 → 三种 chip 都渲染", () => {
    render(
      withQuery(
        <HostHeader host={makeHost({ category: "GPU", group: "AI", tags: ["cuda12"] })} />,
      ),
    );
    const meta = screen.getByTestId("host-header-meta");
    expect(meta.textContent).toMatch(/类型.*GPU/);
    expect(meta.textContent).toMatch(/分组.*AI/);
    expect(meta.textContent).toContain("#cuda12");
  });

  it("clipboard API 不可用时使用旧复制路径", async () => {
    const user = userEvent.setup();
    Object.defineProperty(document, "execCommand", {
      configurable: true,
      value: vi.fn(() => true),
    });
    vi.spyOn(window.navigator, "clipboard", "get").mockReturnValue(undefined as never);

    render(withQuery(<HostHeader host={makeHost()} />));

    await user.click(screen.getByTestId("copy-ssh-btn"));

    expect(document.execCommand).toHaveBeenCalledWith("copy");
    expect(await screen.findByText("SSH 已复制")).toBeInTheDocument();
  });
});
