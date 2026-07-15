import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse, server } from "../test/msw-server";
import { renderWithProviders } from "../test/render";
import App from "../App";
import { addTag, setHostTags } from "../lib/localStore";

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

const HOST_DETAIL = {
  host: {
    id: 7, hostname: "alpha", ssh_target: "root@1.1.1.1",
    category: "zhly", group: "fw", tags: ["nvidia"], enabled: true, notes: null,
    state: "FREE", stale: false,
  },
  kpi: {
    load_ratio: 0.05, load_5m: 0.4, nproc: 8,
    active_users: 0, min_idle_sec: null, disk_root_pct: 10,
    disk_root_free_gb: null, cpu_busy_pct: 25, mem_used_pct: 40,
    users_7d: 3, logins_7d: 12,
  },
  timeline: [{ ts: 1000, state: "FREE", duration_sec: 600 }],
  sessions: [
    { user: "alice", from_ip: "1.1.1.1", login_ts: 1700000000, logout_ts: null, duration_sec: 60, alive: true },
  ],
};

function deferred<T = void>() {
  let resolve!: (value: T | PromiseLike<T>) => void;
  const promise = new Promise<T>((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

beforeEach(() => {
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: createMemoryStorage(),
  });
  window.localStorage.clear();
  server.use(http.get("/api/summary", () => HttpResponse.json(SUMMARY)));
});

test("renders header, kpi, timeline, sessions", async () => {
  server.use(http.get("/api/hosts/7", () => HttpResponse.json(HOST_DETAIL)));
  renderWithProviders(<App />, { route: "/hosts/7" });
  await waitFor(() => {
    expect(screen.getByTestId("host-header")).toHaveTextContent("alpha");
    expect(screen.getByTestId("kpi-grid")).toBeInTheDocument();
    expect(screen.getByTestId("state-timeline")).toBeInTheDocument();
    expect(screen.getByTestId("session-row-0")).toHaveAttribute("data-alive", "true");
  });
});

test("renders reservations only as the first timeline track", async () => {
  const startTs = 1_700_000_000;
  server.use(
    http.get("/api/hosts/7", () =>
      HttpResponse.json({
        ...HOST_DETAIL,
        timeline: [{ ts: startTs, state: "FREE", duration_sec: 86400 }],
        buckets: {
          count: 24,
          bucket_sec: 3600,
          start_ts: startTs,
          login: Array(24).fill(0),
          reboot: Array(24).fill(0),
          login_detail: Array.from({ length: 24 }, () => []),
          login_overflow: Array(24).fill(0),
        },
        overlay: {
          marker: true,
          entries: [
            {
              start_ts: startTs + 3600,
              end_ts: startTs + 10800,
              label: "alice",
              detail: "project-a",
            },
          ],
        },
      }),
    ),
  );

  renderWithProviders(<App />, { route: "/hosts/7?window=24h" });

  expect(await screen.findByTestId("timeline-reservation-row")).toBeInTheDocument();
  expect(screen.getByTestId("timeline-reservation-0")).toHaveTextContent("alice");
  expect(screen.queryByTestId("overlay-entries")).not.toBeInTheDocument();
});

test("shows inline local TagEditor and does not render backend-only tags", async () => {
  const user = userEvent.setup();
  addTag("调试中");
  setHostTags(1, ["调试中"]);
  server.use(
    http.get("/api/hosts/1", () =>
      HttpResponse.json({
        ...HOST_DETAIL,
        host: { ...HOST_DETAIL.host, id: 1, tags: ["backend-only"] },
      }),
    ),
  );

  renderWithProviders(<App />, { route: "/hosts/1" });

  // 本地标签覆盖后端 tags：meta 行直接展示 #调试中,不展示 backend-only
  await screen.findByTestId("host-header-meta");
  expect(screen.getByTestId("host-header-meta")).toHaveTextContent("#调试中");
  expect(screen.queryByText("#backend-only")).not.toBeInTheDocument();

  // 编辑入口存在；点开后 popover 出现,且 catalog 中的"调试中"已被勾选
  await user.click(screen.getByTestId("tag-edit-1"));
  expect(await screen.findByTestId("tag-editor")).toBeInTheDocument();
  expect(screen.getByLabelText("调试中")).toBeChecked();
});

test("updates page tag display immediately when editing local tags", async () => {
  const user = userEvent.setup();
  addTag("调试中");
  server.use(
    http.get("/api/hosts/1", () =>
      HttpResponse.json({
        ...HOST_DETAIL,
        host: { ...HOST_DETAIL.host, id: 1, tags: [] },
      }),
    ),
  );

  renderWithProviders(<App />, { route: "/hosts/1" });

  await screen.findByTestId("host-header-meta");
  // 初始未勾选；meta 行无 #调试中
  expect(screen.getByTestId("host-header-meta")).not.toHaveTextContent("#调试中");

  // 打开编辑器 → 勾选 → meta 行立即反映
  await user.click(screen.getByTestId("tag-edit-1"));
  await screen.findByTestId("tag-editor");
  expect(screen.getByLabelText("调试中")).not.toBeChecked();
  await user.click(screen.getByLabelText("调试中"));

  await waitFor(() => {
    expect(screen.getByTestId("host-header-meta")).toHaveTextContent("#调试中");
  });
});

test("Sample Now triggers POST and refetches", async () => {
  let posted = 0;
  server.use(
    http.get("/api/hosts/7", () => HttpResponse.json(HOST_DETAIL)),
    http.post("/api/hosts/7/sample-now", () => {
      posted++;
      return HttpResponse.json({ ok: true, state: "FREE", ts: 1, error: null });
    }),
  );
  renderWithProviders(<App />, { route: "/hosts/7" });
  const btn = await screen.findByTestId("sample-now-btn");
  await userEvent.click(btn);
  await waitFor(() => expect(posted).toBe(1));
});

test("Sample Now button stays disabled until backend and refresh complete", async () => {
  const backendDone = deferred();
  const refreshDone = deferred();
  let detailGets = 0;
  server.use(
    http.get("/api/hosts/7", async () => {
      detailGets++;
      if (detailGets > 1) await refreshDone.promise;
      return HttpResponse.json(HOST_DETAIL);
    }),
    http.post("/api/hosts/7/sample-now", async () => {
      await backendDone.promise;
      return HttpResponse.json({ ok: true, state: "FREE", ts: 1, error: null });
    }),
  );
  renderWithProviders(<App />, { route: "/hosts/7" });

  const btn = await screen.findByTestId("sample-now-btn");
  await userEvent.click(btn);
  await waitFor(() => expect(btn).toBeDisabled());
  expect(btn).toHaveTextContent("采样中");

  backendDone.resolve();
  await waitFor(() => expect(detailGets).toBe(2));
  expect(btn).toBeDisabled();

  refreshDone.resolve();
  await waitFor(() => expect(btn).not.toBeDisabled());
  expect(btn).toHaveTextContent("立即采样");
});

test("404 shows friendly Chinese message instead of `host api 404` (P2-10)", async () => {
  server.use(http.get("/api/hosts/99999", () =>
    HttpResponse.json({ error: "host not found", trace_id: "x" }, { status: 404 })));
  renderWithProviders(<App />, { route: "/hosts/99999" });
  await waitFor(() => {
    expect(screen.getByRole("alert")).toHaveTextContent("未找到该主机");
  });
});

test("5xx shows friendly Chinese message (P2-10)", async () => {
  server.use(http.get("/api/hosts/7", () =>
    HttpResponse.json({ error: "boom", trace_id: "x" }, { status: 503 })));
  renderWithProviders(<App />, { route: "/hosts/7" });
  await waitFor(() => {
    expect(screen.getByRole("alert")).toHaveTextContent("服务暂时不可用");
  });
});

test("window switch updates URL and refetches", async () => {
  const seen: string[] = [];
  server.use(http.get("/api/hosts/7", ({ request }) => {
    seen.push(new URL(request.url).searchParams.get("window") || "");
    return HttpResponse.json(HOST_DETAIL);
  }));
  renderWithProviders(<App />, { route: "/hosts/7" });
  await screen.findByTestId("host-header");
  await userEvent.click(screen.getByTestId("timeline-window-30d"));
  await waitFor(() => expect(seen).toContain("30d"));
});
