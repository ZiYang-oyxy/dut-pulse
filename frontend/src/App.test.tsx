import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse, server } from "./test/msw-server";
import { renderWithProviders } from "./test/render";
import App from "./App";
import { loadFilters, saveFilters } from "./lib/localStore";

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

const EMPTY_SUMMARY = {
  last_sample_ts: null,
  counts: { BUSY: 0, OCCUPIED: 0, IDLE_R: 0, FREE: 0, UNREACH: 0, AUTHFAIL: 0, STALE: 0 },
  total: 0,
};

beforeEach(() => {
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: createMemoryStorage(),
  });
  server.use(
    http.get("/api/summary", () => HttpResponse.json(EMPTY_SUMMARY)),
    http.get("/api/facets", () =>
      HttpResponse.json({ categories: [], groups: [], tags: [] }),
    ),
    http.get("/api/hosts", () => HttpResponse.json({ hosts: [] })),
    http.get("/api/settings", () => HttpResponse.json({
      load_busy_thr: 0.5, active_idle_min: 30, stale_days: 7,
      sample_interval_sec: 60, ssh_timeout_sec: 8, ssh_concurrency: 16,
      retention_days: 90, raw_excerpt_keep_hours: 24, webhook_url: null,
    })),
  );
});

test("restores stored dashboard filters when URL is empty", async () => {
  saveFilters({
    window: "7d",
    state: ["BUSY"],
    category: [],
    group: [],
    q: "foo",
    localTags: [],
  });

  renderWithProviders(<App />, { route: "/" });

  expect(await screen.findByTestId("page-dashboard")).toBeInTheDocument();
  expect(await screen.findByTestId("active-state")).toHaveTextContent("占用");
  expect(screen.getByTestId("active-q")).toHaveTextContent("foo");
  expect(screen.getByTestId("window-7d")).toHaveAttribute("aria-pressed", "true");
});

test("keeps URL filters and fills missing filters from store", async () => {
  saveFilters({
    window: "7d",
    state: ["BUSY"],
    category: [],
    group: [],
    localTags: [],
  });

  renderWithProviders(<App />, { route: "/?window=24h" });

  expect(await screen.findByTestId("page-dashboard")).toBeInTheDocument();
  expect(screen.getByTestId("window-24h")).toHaveAttribute("aria-pressed", "true");
  expect(await screen.findByTestId("active-state")).toHaveTextContent("占用");
});

test("keeps existing empty-storage behavior at dashboard", async () => {
  renderWithProviders(<App />, { route: "/" });

  expect(await screen.findByTestId("page-dashboard")).toBeInTheDocument();
  expect(screen.getByTestId("window-24h")).toHaveAttribute("aria-pressed", "true");
  expect(screen.queryByTestId("active-filters")).toBeNull();
});

test("syncs URL changes to store without overwriting local tags", async () => {
  saveFilters({
    window: "7d",
    state: ["BUSY"],
    category: [],
    group: [],
    localTags: ["调试中"],
  });

  renderWithProviders(<App />, { route: "/?window=24h" });

  await waitFor(() => {
    expect(loadFilters()).toMatchObject({
      window: "24h",
      state: ["BUSY"],
      localTags: ["调试中"],
    });
  });
});

test("renders Dashboard at /", async () => {
  renderWithProviders(<App />, { route: "/" });
  expect(await screen.findByTestId("page-dashboard")).toBeInTheDocument();
});

test("renders host detail with id from URL", async () => {
  server.use(http.get("/api/hosts/42", () => HttpResponse.json({
    host: {
      id: 42, hostname: "h42", ssh_target: "root@1.1.1.1",
      category: null, group: null, tags: [], enabled: true, notes: null,
      state: "FREE", stale: false,
    },
    kpi: {
      load_ratio: null, load_5m: null, nproc: null, active_users: null,
      min_idle_sec: null, disk_root_pct: null, disk_root_free_gb: null,
      cpu_busy_pct: null, mem_used_pct: null,
      users_7d: 0, logins_7d: 0,
    },
    timeline: [],
    sessions: [],
  })));
  renderWithProviders(<App />, { route: "/hosts/42" });
  expect(await screen.findByTestId("page-host-detail")).toBeInTheDocument();
  expect(await screen.findByTestId("host-header")).toHaveTextContent("h42");
});

test("renders settings at /settings", async () => {
  renderWithProviders(<App />, { route: "/settings" });
  expect(await screen.findByTestId("page-settings")).toBeInTheDocument();
});

test("nav links exist in header", async () => {
  renderWithProviders(<App />, { route: "/" });
  expect(await screen.findByTestId("nav-dashboard")).toBeInTheDocument();
  expect(screen.getByTestId("nav-settings")).toBeInTheDocument();
});

test("header renders SummaryStrip at /", async () => {
  renderWithProviders(<App />, { route: "/" });
  expect(await screen.findByTestId("summary-strip")).toBeInTheDocument();
});

test("header renders SummaryStrip on /settings", async () => {
  renderWithProviders(<App />, { route: "/settings" });
  expect(await screen.findByTestId("page-settings")).toBeInTheDocument();
  expect(screen.getByTestId("summary-strip")).toBeInTheDocument();
});

test("refresh button exists in FilterBar and not in header", async () => {
  renderWithProviders(<App />, { route: "/" });
  const btn = await screen.findByTestId("refresh-button");
  const headers = document.querySelectorAll("header");
  for (const h of Array.from(headers)) {
    expect(h.contains(btn)).toBe(false);
  }
});

test("refresh button absent on /settings", async () => {
  renderWithProviders(<App />, { route: "/settings" });
  await screen.findByTestId("page-settings");
  expect(screen.queryByTestId("refresh-button")).toBeNull();
});
