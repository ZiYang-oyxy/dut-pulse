import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse, server } from "../test/msw-server";
import { renderWithProviders } from "../test/render";
import App from "../App";
import { addTag, saveFilters, setHostTags } from "../lib/localStore";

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

const BASE_FILTERS = {
  window: "24h" as const,
  state: [],
  category: [],
  group: [],
  localTags: [],
};

function hostFixture(id: number, hostname: string) {
  return {
    id, hostname, ssh_target: `root@1.1.1.${id}`,
    category: null, group: null, tags: [], state: "FREE" as const, stale: false,
    current: {
      load_ratio: null, load_5m: null, nproc: null, active_users: null,
      min_idle_sec: null, top_user: null, top_user_from: null,
      disk_root_pct: null, cpu_busy_pct: null, mem_used_pct: null, last_login_ts: null,
    },
    heatmap: Array(24).fill("FREE"),
    vacancy_rate: 1.0,
    login_heatmap: Array(24).fill(0),
  };
}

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
  saveFilters({ ...BASE_FILTERS, localTags: ["调试中"] });
  addTag("调试中");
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

test("does not forward URL tag filters when local tag filters are empty", async () => {
  const hostRequestUrls: string[] = [];
  saveFilters({ ...BASE_FILTERS, localTags: [] });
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

test("omits host query limit when local tag filters are selected", async () => {
  const hostRequestUrls: string[] = [];
  saveFilters({ ...BASE_FILTERS, localTags: ["调试中"] });
  setHostTags(1, ["调试中"]);

  server.use(
    http.get("/api/hosts", ({ request }) => {
      hostRequestUrls.push(request.url);
      return HttpResponse.json({ hosts: [hostFixture(1, "alpha")] });
    }),
  );

  renderWithProviders(<App />, { route: "/?state=FREE" });

  await waitFor(() => {
    expect(screen.getByText("alpha")).toBeInTheDocument();
  });
  const dashboardUrl = hostRequestUrls.find((url) =>
    new URL(url).searchParams.getAll("state").includes("FREE"),
  );
  expect(dashboardUrl).toBeDefined();
  expect(new URL(dashboardUrl!).searchParams.has("limit")).toBe(false);
});

test("filters loaded hosts by selected local tags on the client", async () => {
  saveFilters({ ...BASE_FILTERS, localTags: ["调试中"] });
  setHostTags(1, ["调试中"]);
  setHostTags(2, []);

  server.use(http.get("/api/hosts", () => HttpResponse.json({
    hosts: [hostFixture(1, "alpha"), hostFixture(2, "bravo")],
  })));

  renderWithProviders(<App />, { route: "/" });

  await waitFor(() => {
    expect(screen.getByText("alpha")).toBeInTheDocument();
  });
  expect(screen.queryByText("bravo")).not.toBeInTheDocument();
});

test("requires every selected local tag to be present on a host", async () => {
  saveFilters({ ...BASE_FILTERS, localTags: ["调试中", "常用"] });
  setHostTags(1, ["调试中", "常用"]);
  setHostTags(2, ["调试中"]);

  server.use(http.get("/api/hosts", () => HttpResponse.json({
    hosts: [hostFixture(1, "alpha"), hostFixture(2, "bravo")],
  })));

  renderWithProviders(<App />, { route: "/" });

  await waitFor(() => {
    expect(screen.getByText("alpha")).toBeInTheDocument();
  });
  expect(screen.queryByText("bravo")).not.toBeInTheDocument();
});

test("header summary reflects local tag filtered hosts", async () => {
  saveFilters({ ...BASE_FILTERS, localTags: ["调试中"] });
  setHostTags(1, ["调试中"]);
  setHostTags(2, []);

  server.use(http.get("/api/hosts", () => HttpResponse.json({
    hosts: [hostFixture(1, "alpha"), hostFixture(2, "bravo")],
  })));

  renderWithProviders(<App />, { route: "/" });

  await waitFor(() => {
    expect(screen.getByText("alpha")).toBeInTheDocument();
  });
  expect(screen.queryByText("bravo")).not.toBeInTheDocument();
  expect(screen.getByTestId("summary-total")).toHaveTextContent("1");
  expect(screen.getByTestId("summary-FREE")).toHaveTextContent("1");
});

test("header summary does not fall back to global summary while local tags are active", async () => {
  let summaryCalls = 0;
  saveFilters({ ...BASE_FILTERS, localTags: ["调试中"] });
  addTag("调试中");

  server.use(
    http.get("/api/summary", () => {
      summaryCalls += 1;
      return HttpResponse.json({
        last_sample_ts: 1,
        total: 99,
        counts: {
          BUSY: 0,
          OCCUPIED: 0,
          IDLE_R: 0,
          FREE: 99,
          UNREACH: 0,
          AUTHFAIL: 0,
          STALE: 0,
        },
      });
    }),
    http.get("/api/hosts", () =>
      HttpResponse.json({ error: "boom", trace_id: "x" }, { status: 500 }),
    ),
  );

  renderWithProviders(<App />, { route: "/" });

  await waitFor(() => {
    expect(screen.getByRole("alert")).toHaveTextContent(/hosts api 500/);
  });
  expect(summaryCalls).toBe(0);
  expect(screen.getByTestId("summary-total")).toHaveTextContent("0");
});

test("keeps default host query limit when local tag filters are empty", async () => {
  const hostRequestUrls: string[] = [];
  saveFilters({ ...BASE_FILTERS, localTags: [] });
  server.use(
    http.get("/api/hosts", ({ request }) => {
      hostRequestUrls.push(request.url);
      return HttpResponse.json({ hosts: [hostFixture(1, "alpha")] });
    }),
  );

  renderWithProviders(<App />, { route: "/" });

  await waitFor(() => {
    expect(screen.getByText("alpha")).toBeInTheDocument();
  });
  expect(hostRequestUrls.every((url) => new URL(url).searchParams.get("limit") !== "10000"))
    .toBe(true);
});

test("shows error banner on hosts api failure", async () => {
  server.use(http.get("/api/hosts", () =>
    HttpResponse.json({ error: "boom", trace_id: "x" }, { status: 500 })));
  renderWithProviders(<App />, { route: "/" });
  await waitFor(() => {
    expect(screen.getByRole("alert")).toHaveTextContent(/hosts api 500/);
  });
});
