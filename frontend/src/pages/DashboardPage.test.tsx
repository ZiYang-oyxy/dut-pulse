import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse, server } from "../test/msw-server";
import { renderWithProviders } from "../test/render";
import App from "../App";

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

const SUMMARY = {
  last_sample_ts: 1, total: 1,
  counts: { BUSY: 0, OCCUPIED: 0, IDLE_R: 0, FREE: 1, UNREACH: 0, AUTHFAIL: 0, STALE: 0 },
};

beforeEach(() => {
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: createMemoryStorage(),
  });
  Object.defineProperty(window, "scrollTo", {
    configurable: true,
    value: vi.fn(),
  });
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

test("does not forward URL tag filters to host queries", async () => {
  const hostRequestUrls: string[] = [];
  server.use(
    http.get("/api/hosts", ({ request }) => {
      hostRequestUrls.push(request.url);
      return HttpResponse.json({ hosts: [] });
    }),
  );

  renderWithProviders(<App />, { route: "/?tag=backend" });

  await waitFor(() => {
    expect(hostRequestUrls.length).toBeGreaterThan(0);
  });
  expect(hostRequestUrls.every((url) => !new URL(url).searchParams.has("tag"))).toBe(true);
});

test("shows error banner on hosts api failure", async () => {
  server.use(http.get("/api/hosts", () =>
    HttpResponse.json({ error: "boom", trace_id: "x" }, { status: 500 })));
  renderWithProviders(<App />, { route: "/" });
  await waitFor(() => {
    expect(screen.getByRole("alert")).toHaveTextContent(/hosts api 500/);
  });
});
