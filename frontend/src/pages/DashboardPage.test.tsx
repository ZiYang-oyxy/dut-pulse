import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse, server } from "../test/msw-server";
import { renderWithProviders } from "../test/render";
import App from "../App";

const SUMMARY = {
  last_sample_ts: 1, total: 1,
  counts: { BUSY: 0, OCCUPIED: 0, IDLE_R: 0, FREE: 1, UNREACH: 0, AUTHFAIL: 0, STALE: 0 },
};

beforeEach(() => {
  server.use(http.get("/api/summary", () => HttpResponse.json(SUMMARY)));
  server.use(
    http.get("/api/facets", () =>
      HttpResponse.json({ categories: [], groups: [], tags: [] }),
    ),
  );
});

test("renders host list from /api/hosts", async () => {
  server.use(http.get("/api/hosts", () => HttpResponse.json({
    hosts: [{
      id: 1, hostname: "alpha", ssh_target: "root@1.1.1.1",
      category: null, group: null, tags: [], state: "FREE", stale: false,
      current: {
        load_ratio: null, load_5m: null, nproc: null, active_users: null,
        min_idle_sec: null, top_user: null, top_user_from: null,
        disk_root_pct: null, cpu_busy_pct: null, mem_used_pct: null, last_login_ts: null,
      },
      heatmap: Array(24).fill("FREE"),
      vacancy_rate: 1.0,
      login_heatmap: Array(24).fill(0),
    }],
  })));
  renderWithProviders(<App />, { route: "/" });
  await waitFor(() => {
    expect(screen.getByText("alpha")).toBeInTheDocument();
  });
});

test("shows error banner on hosts api failure", async () => {
  server.use(http.get("/api/hosts", () =>
    HttpResponse.json({ error: "boom", trace_id: "x" }, { status: 500 })));
  renderWithProviders(<App />, { route: "/" });
  await waitFor(() => {
    expect(screen.getByRole("alert")).toHaveTextContent(/hosts api 500/);
  });
});
