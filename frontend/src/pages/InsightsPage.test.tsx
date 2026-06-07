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
  top_users: [
    { user: "alice", session_sec: 7200, host_count: 2 },
    { user: "bob", session_sec: 3600, host_count: 1 },
  ],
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

const DAILY = {
  window: "30d",
  window_start_ts: 0,
  window_end_ts: 86400,
  tz: "Asia/Shanghai",
  days: [
    {
      date: "2026-06-01",
      busy_pct: 20,
      occupancy_pct: 50,
      waste_pct: 30,
      online_pct: 95,
      sample_count: 100,
    },
    {
      date: "2026-06-02",
      busy_pct: 25,
      occupancy_pct: 60,
      waste_pct: 35,
      online_pct: 90,
      sample_count: 100,
    },
  ],
};

beforeEach(() => {
  server.use(
    http.get("/api/summary", () => HttpResponse.json(SUMMARY)),
    http.get("/api/facets", () => HttpResponse.json(FACETS)),
    http.get("/api/insights/utilization", () => HttpResponse.json(UTIL)),
    http.get("/api/insights/heatmap", () => HttpResponse.json(HEAT)),
    http.get("/api/insights/daily", () => HttpResponse.json(DAILY)),
  );
});

test("整合页同时渲染 5 个 section 与所有视图", async () => {
  renderWithProviders(<App />, { route: "/insights" });
  await waitFor(() => {
    expect(screen.getByTestId("page-insights")).toBeInTheDocument();
    expect(screen.getByTestId("filter-bar")).toBeInTheDocument();
    // 5 个 section 锚
    expect(screen.getByTestId("section-overview")).toBeInTheDocument();
    expect(screen.getByTestId("section-rhythm")).toBeInTheDocument();
    expect(screen.getByTestId("section-long-term")).toBeInTheDocument();
    expect(screen.getByTestId("section-users")).toBeInTheDocument();
    expect(screen.getByTestId("section-ranking")).toBeInTheDocument();
    // 每个 section 内的组件都活
    expect(screen.getByTestId("insights-summary")).toBeInTheDocument();
    expect(screen.getByTestId("state-distribution-bar")).toBeInTheDocument();
    expect(screen.getByTestId("heatmap-week-hour")).toBeInTheDocument();
    expect(screen.getByTestId("trend-line-chart")).toBeInTheDocument();
    expect(screen.getByTestId("calendar-heatmap")).toBeInTheDocument();
    expect(screen.getByTestId("top-users-list")).toBeInTheDocument();
    expect(screen.getByTestId("utilization-table")).toBeInTheDocument();
    expect(screen.getByTestId("row-1")).toHaveTextContent("alpha");
  });
  // FilterBar 不再展示窗口切换 + state + refresh
  expect(screen.queryByTestId("window-bar")).not.toBeInTheDocument();
  expect(screen.queryByTestId("filter-state")).not.toBeInTheDocument();
  expect(screen.queryByTestId("refresh-button")).not.toBeInTheDocument();
});

test("utilization 用 7d、daily 用 30d 两套窗口分别请求", async () => {
  let utilWindow = "";
  let dailyWindow = "";
  let heatWindow = "";
  server.use(
    http.get("/api/insights/utilization", ({ request }) => {
      utilWindow = new URL(request.url).searchParams.get("window") ?? "";
      return HttpResponse.json(UTIL);
    }),
    http.get("/api/insights/daily", ({ request }) => {
      dailyWindow = new URL(request.url).searchParams.get("window") ?? "";
      return HttpResponse.json(DAILY);
    }),
    http.get("/api/insights/heatmap", ({ request }) => {
      heatWindow = new URL(request.url).searchParams.get("window") ?? "";
      return HttpResponse.json(HEAT);
    }),
  );
  renderWithProviders(<App />, { route: "/insights" });
  await waitFor(() => {
    expect(utilWindow).toBe("7d");
    expect(heatWindow).toBe("7d");
    expect(dailyWindow).toBe("30d");
  });
});

test("点击列表表头按 busy_pct 反向排序", async () => {
  renderWithProviders(<App />, { route: "/insights" });
  await screen.findByTestId("row-1");
  await userEvent.click(screen.getByTestId("col-busy_pct"));
  await waitFor(() => {
    const rows = screen.getAllByTestId(/^row-/);
    expect(rows[0]).toHaveAttribute("data-testid", "row-2");
  });
});

test("打开周报抽屉显示 markdown", async () => {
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

test("filter 多选 category 串到三套接口", async () => {
  const seenCategories: Record<string, string[]> = {};
  server.use(
    http.get("/api/insights/utilization", ({ request }) => {
      seenCategories.util = new URL(request.url).searchParams.getAll("category");
      return HttpResponse.json(UTIL);
    }),
    http.get("/api/insights/heatmap", ({ request }) => {
      seenCategories.heat = new URL(request.url).searchParams.getAll("category");
      return HttpResponse.json(HEAT);
    }),
    http.get("/api/insights/daily", ({ request }) => {
      seenCategories.daily = new URL(request.url).searchParams.getAll("category");
      return HttpResponse.json(DAILY);
    }),
  );
  renderWithProviders(<App />, { route: "/insights?category=prod&category=dev" });
  await waitFor(() => {
    expect(seenCategories.util).toEqual(["prod", "dev"]);
    expect(seenCategories.heat).toEqual(["prod", "dev"]);
    expect(seenCategories.daily).toEqual(["prod", "dev"]);
  });
});
