import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useLocation } from "react-router-dom";
import { http, HttpResponse, server } from "../test/msw-server";
import { renderWithProviders } from "../test/render";
import { SummaryStrip } from "./SummaryStrip";
import type { HostListItem, State } from "../types";

/** Companion component to expose current URL in tests */
function LocationProbe() {
  const loc = useLocation();
  return (
    <div data-testid="location-probe">{loc.pathname + loc.search}</div>
  );
}

// Helper to build a minimal HostListItem for testing
const HOST = (id: number, state: State, stale = false): HostListItem => ({
  id,
  hostname: `h${id}`,
  ssh_target: `root@h${id}`,
  category: null,
  group: null,
  tags: [],
  state,
  stale,
  current: {
    load_ratio: null, load_5m: null, nproc: null, active_users: null,
    min_idle_sec: null, top_user: null, top_user_from: null,
    disk_root_pct: null, cpu_busy_pct: null, mem_used_pct: null,
    last_login_ts: null,
  },
  heatmap: [],
  vacancy_rate: null,
  login_heatmap: [],
});

test("renders state counts from /api/summary (mixed)", async () => {
  server.use(http.get("/api/summary", () =>
    HttpResponse.json({
      last_sample_ts: 1, total: 25,
      counts: { BUSY: 3, OCCUPIED: 7, IDLE_R: 2, FREE: 12, UNREACH: 1, AUTHFAIL: 0, STALE: 4 },
      heatmap_24h: ["FREE", "BUSY", "FREE", ...Array(21).fill("NONE")],
    }),
  ));
  renderWithProviders(<SummaryStrip />);
  await waitFor(() => {
    expect(screen.getByTestId("summary-BUSY")).toHaveTextContent("占用");
    expect(screen.getByTestId("summary-BUSY")).toHaveTextContent("3");
    expect(screen.getByTestId("summary-FREE")).toHaveTextContent("空闲");
    expect(screen.getByTestId("summary-FREE")).toHaveTextContent("12");
    expect(screen.getByTestId("summary-STALE")).toHaveTextContent("沉寂");
    expect(screen.getByTestId("summary-STALE")).toHaveTextContent("4");
    expect(screen.getByTestId("summary-total")).toHaveTextContent("25");
    expect(screen.getByTestId("summary-sparkline")).toBeInTheDocument();
  });
});

test("hides sparkline when heatmap_24h missing or all-empty (P1-7)", async () => {
  server.use(http.get("/api/summary", () =>
    HttpResponse.json({
      last_sample_ts: 1, total: 0,
      counts: { BUSY: 0, OCCUPIED: 0, IDLE_R: 0, FREE: 0, UNREACH: 0, AUTHFAIL: 0, STALE: 0 },
    }),
  ));
  renderWithProviders(<SummaryStrip />);
  await waitFor(() => {
    expect(screen.getByTestId("summary-total")).toHaveTextContent("0");
  });
  expect(screen.queryByTestId("summary-sparkline")).toBeNull();
});

test("hides chips with zero count", async () => {
  server.use(http.get("/api/summary", () =>
    HttpResponse.json({
      last_sample_ts: 1, total: 6,
      counts: { BUSY: 0, OCCUPIED: 0, IDLE_R: 0, FREE: 6, UNREACH: 0, AUTHFAIL: 0, STALE: 0 },
    }),
  ));
  renderWithProviders(<SummaryStrip />);
  await waitFor(() => {
    expect(screen.getByTestId("summary-FREE")).toBeInTheDocument();
    expect(screen.getByTestId("summary-total")).toHaveTextContent("6");
  });
  expect(screen.queryByTestId("summary-BUSY")).toBeNull();
  expect(screen.queryByTestId("summary-OCCUPIED")).toBeNull();
  expect(screen.queryByTestId("summary-STALE")).toBeNull();
});

test("renders all chips when all non-zero", async () => {
  server.use(http.get("/api/summary", () =>
    HttpResponse.json({
      last_sample_ts: 1, total: 18,
      counts: { BUSY: 1, OCCUPIED: 2, IDLE_R: 3, FREE: 4, UNREACH: 5, AUTHFAIL: 0, STALE: 3 },
    }),
  ));
  renderWithProviders(<SummaryStrip />);
  await waitFor(() => {
    ["BUSY", "OCCUPIED", "IDLE_R", "FREE", "UNREACH", "STALE"].forEach((s) => {
      expect(screen.getByTestId(`summary-${s}`)).toBeInTheDocument();
    });
  });
});

test("shows error banner on api failure", async () => {
  server.use(http.get("/api/summary", () =>
    HttpResponse.json({ error: "boom", trace_id: "x" }, { status: 500 })));
  renderWithProviders(<SummaryStrip />);
  await waitFor(() => {
    expect(screen.getByRole("alert")).toHaveTextContent(/summary api 500/);
  });
});

// ── New tests for hosts prop, compact prop, and responsive classes ──

test("renders counts derived from hosts prop, not /api/summary", async () => {
  // 5 hosts: 2 BUSY, 1 FREE, 1 IDLE_R, 1 stale FREE
  const hosts = [
    HOST(1, "BUSY"),
    HOST(2, "BUSY"),
    HOST(3, "FREE"),
    HOST(4, "IDLE_R"),
    HOST(5, "FREE", true), // stale
  ];
  renderWithProviders(<SummaryStrip hosts={hosts} />);
  // Should render synchronously (no network call needed)
  expect(screen.getByTestId("summary-total")).toHaveTextContent("5");
  expect(screen.getByTestId("summary-BUSY")).toHaveTextContent("2");
  expect(screen.getByTestId("summary-STALE")).toHaveTextContent("1");
});

test("hides sparkline in hosts-derived mode", () => {
  const hosts = [HOST(1, "BUSY"), HOST(2, "FREE")];
  renderWithProviders(<SummaryStrip hosts={hosts} />);
  expect(screen.queryByTestId("summary-sparkline")).toBeNull();
});

test("compact mode applies smaller font classes", () => {
  renderWithProviders(<SummaryStrip compact hosts={[]} />);
  const totalEl = screen.getByTestId("summary-total");
  expect(totalEl).toHaveClass("text-[24px]");
});

test("responsive: state chip label hidden below md", () => {
  const hosts = [HOST(1, "BUSY")];
  renderWithProviders(<SummaryStrip compact hosts={hosts} />);
  const chip = screen.getByTestId("summary-BUSY");
  // The label span should have the responsive hide class
  const labelSpan = chip.querySelector("span.hidden");
  expect(labelSpan).not.toBeNull();
  expect(labelSpan).toHaveClass("md:inline");
});

test("responsive: sparkline wrapper has hidden xl:block", async () => {
  server.use(http.get("/api/summary", () =>
    HttpResponse.json({
      last_sample_ts: 1, total: 3,
      counts: { BUSY: 3, OCCUPIED: 0, IDLE_R: 0, FREE: 0, UNREACH: 0, AUTHFAIL: 0, STALE: 0 },
      heatmap_24h: ["BUSY", "BUSY", "FREE"],
    }),
  ));
  renderWithProviders(<SummaryStrip />);
  await waitFor(() => {
    expect(screen.getByTestId("summary-sparkline")).toBeInTheDocument();
  });
  const sparkline = screen.getByTestId("summary-sparkline");
  const wrapper = sparkline.parentElement as HTMLElement;
  expect(wrapper).toHaveClass("hidden");
  expect(wrapper).toHaveClass("xl:block");
});

test("chip click on non-dashboard page navigates to /?state=BUSY", async () => {
  const user = userEvent.setup();
  const hosts = [HOST(1, "BUSY"), HOST(2, "FREE")];
  // Render with a custom wrapper that includes the LocationProbe
  const { QueryClient, QueryClientProvider } = await import("@tanstack/react-query");
  const { render } = await import("@testing-library/react");
  const { MemoryRouter } = await import("react-router-dom");
  const { ToastProvider } = await import("../components/ui/Toast");
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/settings"]}>
        <ToastProvider>
          <SummaryStrip hosts={hosts} />
          <LocationProbe />
        </ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );

  // Initially on /settings — probe reflects that
  expect(screen.getByTestId("location-probe")).toHaveTextContent("/settings");

  // Chip should not be disabled
  const chip = screen.getByTestId("summary-BUSY");
  expect(chip).not.toBeDisabled();

  // Click navigates to /?state=BUSY
  await user.click(chip);
  expect(screen.getByTestId("location-probe")).toHaveTextContent("/?state=BUSY");
});
