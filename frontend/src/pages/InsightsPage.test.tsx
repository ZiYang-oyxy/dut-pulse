import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse, server } from "../test/msw-server";
import { renderWithProviders } from "../test/render";
import App from "../App";

const SUMMARY = {
  last_sample_ts: 1,
  total: 2,
  counts: { BUSY: 0, OCCUPIED: 0, IDLE_R: 0, FREE: 2, UNREACH: 0, AUTHFAIL: 0, STALE: 0 },
};

const UTIL = {
  window: "7d",
  window_start_ts: 0,
  window_end_ts: 86400,
  summary: {
    host_count: 2,
    busy_pct: 47.5,
    occupancy_pct: 51.5,
    waste_pct: 4.0,
    online_pct: 90.0,
  },
  rows: [
    {
      host_id: 1,
      hostname: "alpha",
      category: null,
      group: null,
      tags: ["prod"],
      busy_pct: 90.0,
      occupancy_pct: 95.0,
      waste_pct: 5.0,
      online_pct: 100.0,
      users_uniq: 2,
      reboots: 0,
      top_user: "alice",
      top_user_session_sec: 7200,
    },
    {
      host_id: 2,
      hostname: "beta",
      category: null,
      group: null,
      tags: [],
      busy_pct: 5.0,
      occupancy_pct: 8.0,
      waste_pct: 3.0,
      online_pct: 80.0,
      users_uniq: 1,
      reboots: 0,
      top_user: "bob",
      top_user_session_sec: 60,
    },
  ],
};

const HEAT = {
  window: "7d",
  window_start_ts: 0,
  window_end_ts: 86400,
  tz: "Asia/Shanghai",
  cells: [
    { dow: 1, hour: 0, occupancy_pct: 10.0, sample_count: 100 },
    { dow: 1, hour: 14, occupancy_pct: 80.0, sample_count: 100 },
  ],
};

beforeEach(() => {
  server.use(
    http.get("/api/summary", () => HttpResponse.json(SUMMARY)),
    http.get("/api/insights/utilization", () => HttpResponse.json(UTIL)),
    http.get("/api/insights/heatmap", () => HttpResponse.json(HEAT)),
  );
});

test("renders summary, heatmap and utilization rows", async () => {
  renderWithProviders(<App />, { route: "/insights" });
  await waitFor(() => {
    expect(screen.getByTestId("page-insights")).toBeInTheDocument();
    expect(screen.getByTestId("insights-summary")).toBeInTheDocument();
    expect(screen.getByTestId("heatmap-week-hour")).toBeInTheDocument();
    expect(screen.getByTestId("utilization-table")).toBeInTheDocument();
    expect(screen.getByTestId("row-1")).toHaveTextContent("alpha");
    expect(screen.getByTestId("row-2")).toHaveTextContent("beta");
  });
  // 默认按 busy_pct desc → alpha 排在 beta 前面(已经满足)
  const rows = screen.getAllByTestId(/^row-/);
  expect(rows[0]).toHaveAttribute("data-testid", "row-1");
});

test("clicking column header toggles sort direction", async () => {
  renderWithProviders(<App />, { route: "/insights" });
  await screen.findByTestId("row-1");
  // 点击 busy_pct 列头切换为 asc → beta(5%) 在 alpha(90%) 前
  await userEvent.click(screen.getByTestId("col-busy_pct"));
  await waitFor(() => {
    const rows = screen.getAllByTestId(/^row-/);
    expect(rows[0]).toHaveAttribute("data-testid", "row-2");
  });
});

test("opens report drawer and shows markdown", async () => {
  server.use(
    http.get("/api/insights/report", () =>
      HttpResponse.json({
        window: "7d",
        generated_ts: 1717718400,
        tz: "Asia/Shanghai",
        markdown: "# DUT Pulse 周报\n\n## 全池摘要\n",
      }),
    ),
  );
  renderWithProviders(<App />, { route: "/insights" });
  await screen.findByTestId("row-1");
  await userEvent.click(screen.getByTestId("insights-export"));
  await waitFor(() => {
    expect(screen.getByTestId("report-drawer")).toBeInTheDocument();
    expect(screen.getByTestId("report-markdown")).toHaveTextContent("DUT Pulse 周报");
  });
});

test("window switcher updates URL and refetches", async () => {
  let lastWindow = "";
  server.use(
    http.get("/api/insights/utilization", ({ request }) => {
      lastWindow = new URL(request.url).searchParams.get("window") ?? "";
      return HttpResponse.json({ ...UTIL, window: lastWindow as "7d" });
    }),
  );
  renderWithProviders(<App />, { route: "/insights?window=7d" });
  await screen.findByTestId("row-1");
  await userEvent.click(screen.getByTestId("insights-window-30d"));
  await waitFor(() => expect(lastWindow).toBe("30d"));
});
