import { act, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { Skeleton } from "./Skeleton";
import { ToastProvider, useToast } from "./Toast";
import { RefreshIndicator } from "./RefreshIndicator";

describe("Skeleton", () => {
  it("merges className and is aria-hidden", () => {
    render(<Skeleton className="h-4 w-12" />);
    const el = screen.getByTestId("skeleton");
    expect(el.className).toContain("h-4");
    expect(el).toHaveAttribute("aria-hidden", "true");
  });
});

function ToastButtons() {
  const t = useToast();
  return (
    <>
      <button onClick={() => t.success("已保存")}>S</button>
      <button onClick={() => t.error("失败")}>E</button>
    </>
  );
}

describe("Toast", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  it("success appears then auto-dismisses after 4s", () => {
    render(
      <ToastProvider>
        <ToastButtons />
      </ToastProvider>,
    );
    fireEvent.click(screen.getByText("S"));
    expect(screen.getByTestId("toast")).toHaveTextContent("已保存");
    act(() => {
      vi.advanceTimersByTime(4001);
    });
    expect(screen.queryByTestId("toast")).toBeNull();
  });

  it("multiple toasts stack", () => {
    render(
      <ToastProvider>
        <ToastButtons />
      </ToastProvider>,
    );
    fireEvent.click(screen.getByText("S"));
    fireEvent.click(screen.getByText("E"));
    const region = screen.getByTestId("toast-region");
    expect(region.querySelectorAll("[data-variant]").length).toBe(2);
  });
});

describe("RefreshIndicator", () => {
  it("shows '刷新中…' when a watched query is fetching", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    function Probe() {
      useQuery({
        queryKey: ["hosts", "x"],
        queryFn: () =>
          new Promise<string>((res) => {
            setTimeout(() => res("ok"), 10_000);
          }),
      });
      return null;
    }
    render(
      <QueryClientProvider client={qc}>
        <Probe />
        <RefreshIndicator />
      </QueryClientProvider>,
    );
    const el = await screen.findByTestId("refresh-indicator", { }, { timeout: 3000 });
    // Wait until the indicator transitions to fetching state
    await screen.findByText("刷新中…", { }, { timeout: 3000 });
    expect(el).toHaveAttribute("data-state", "fetching");
  });
});
