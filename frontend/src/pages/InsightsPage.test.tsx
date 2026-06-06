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

const FACETS = {
  categories: ["prod", "dev"],
  groups: ["g1"],
  tags: ["a", "b"],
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
      category: "prod",
      group: "g1",
      tags: ["a"],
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
      category: "dev",
      group: "g1",
      tags: ["b"],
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
    http.get("/api/facets", () => HttpResponse.json(FACETS)),
    http.get("/api/insights/utilization", () => HttpResponse.json(UTIL)),
    http.get("/api/insights/heatmap", () => HttpResponse.json(HEAT)),
  );
});

test("renders summary, heatmap, table and FilterBar", async () => {
  renderWithProviders(<App />, { route: "/insights" });
  await waitFor(() => {
    expect(screen.getByTestId("page-insights")).toBeInTheDocument();
    expect(screen.getByTestId("filter-bar")).toBeInTheDocument();
    expect(screen.getByTestId("insights-summary")).toBeInTheDocument();
    expect(screen.getByTestId("heatmap-week-hour")).toBeInTheDocument();
    expect(screen.getByTestId("utilization-table")).toBeInTheDocument();
    expect(screen.getByTestId("row-1")).toHaveTextContent("alpha");
    expect(screen.getByTestId("row-2")).toHaveTextContent("beta");
  });
  // state 多选不应出现在 Insights
  expect(screen.queryByTestId("filter-state")).not.toBeInTheDocument();
  // refresh 按钮也隐藏
  expect(screen.queryByTestId("refresh-button")).not.toBeInTheDocument();
});

test("clicking column header toggles sort direction", async () => {
  renderWithProviders(<App />, { route: "/insights" });
  await screen.findByTestId("row-1");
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

test("window switch updates URL and refetches", async () => {
  let lastWindow = "";
  server.use(
    http.get("/api/insights/utilization", ({ request }) => {
      lastWindow = new URL(request.url).searchParams.get("window") ?? "";
      return HttpResponse.json({ ...UTIL, window: lastWindow as "7d" });
    }),
  );
  renderWithProviders(<App />, { route: "/insights" });
  await screen.findByTestId("row-1");
  // FilterBar 的 window-30d 按钮
  await userEvent.click(screen.getByTestId("window-30d"));
  await waitFor(() => expect(lastWindow).toBe("30d"));
});

test("filter passes category param to insights endpoint (multi-select)", async () => {
  let lastCategories: string[] = [];
  server.use(
    http.get("/api/insights/utilization", ({ request }) => {
      lastCategories = new URL(request.url).searchParams.getAll("category");
      return HttpResponse.json(UTIL);
    }),
  );
  renderWithProviders(<App />, { route: "/insights?category=prod&category=dev" });
  await waitFor(() => expect(lastCategories).toEqual(["prod", "dev"]));
});
