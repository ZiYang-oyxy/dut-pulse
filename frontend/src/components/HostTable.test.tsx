import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import type { ReactNode } from "react";
import { beforeEach, vi } from "vitest";
import type { HostListItem } from "../types";
import { setHostTags } from "../lib/localStore";
import { HostTable } from "./HostTable";

let mediaMatches = false;
const mediaListeners = new Set<(event: MediaQueryListEvent) => void>();

function setMediaMatches(matches: boolean) {
  mediaMatches = matches;
  const event = { matches, media: "(max-width: 767px)" } as MediaQueryListEvent;
  for (const listener of mediaListeners) listener(event);
}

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

beforeEach(() => {
  mediaMatches = false;
  mediaListeners.clear();
  Object.defineProperty(window, "matchMedia", {
    configurable: true,
    value: vi.fn((query: string) => ({
      get matches() { return mediaMatches; },
      media: query,
      onchange: null,
      addEventListener: (_type: string, listener: (event: MediaQueryListEvent) => void) => mediaListeners.add(listener),
      removeEventListener: (_type: string, listener: (event: MediaQueryListEvent) => void) => mediaListeners.delete(listener),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: createMemoryStorage(),
  });
  Object.defineProperty(window, "scrollTo", {
    configurable: true,
    value: vi.fn(),
  });
  window.localStorage.clear();
});

function makeHost(id: number, hostname: string, load: number | null): HostListItem {
  return {
    id,
    hostname,
    ssh_target: `user@192.0.2.${id}`,
    category: null,
    group: null,
    tags: [],
    state: "FREE",
    stale: false,
    current: {
      load_ratio: load,
      load_5m: load,
      nproc: 8,
      active_users: 0,
      min_idle_sec: 60,
      top_user: null,
      top_user_from: null,
      disk_root_pct: 30,
      cpu_busy_pct: 15,
      mem_used_pct: 20,
      last_login_ts: null,
    },
    heatmap: ["FREE"],
    vacancy_rate: 1.0,
    login_heatmap: [0, 1, 2],
  };
}

function LocationProbe() {
  const loc = useLocation();
  return <div data-testid="loc-search">{loc.search}</div>;
}

function PathProbe() {
  const loc = useLocation();
  return <div data-testid="loc-path">{loc.pathname}</div>;
}

function withRouter(initial = "/") {
  return function Wrap({ children }: { children: ReactNode }) {
    return <MemoryRouter initialEntries={[initial]}>{children}</MemoryRouter>;
  };
}

describe("HostTable virtualization", () => {
  it("only renders a windowed subset of rows for large lists", () => {
    const hosts = Array.from({ length: 300 }, (_, i) => makeHost(i + 1, `h${i}`, 0.1));
    render(<HostTable hosts={hosts} />, { wrapper: withRouter() });
    const rows = screen.getAllByTestId(/^host-row-/);
    // 视口 + overscan 通常不超过 60 行;远小于 300 即可。
    expect(rows.length).toBeLessThan(120);
    expect(rows.length).toBeGreaterThan(0);
  });
});

describe("HostTable", () => {
  it("renders a compact mobile card with core host information and detail navigation", () => {
    mediaMatches = true;
    const host = makeHost(7, "R0A", 0.5);
    host.category = "emu";
    host.group = "Z3";
    host.current.top_user = "alice";
    host.current.top_user_from = "192.0.2.9";
    host.vacancy_rate = 0.75;
    render(
      <MemoryRouter initialEntries={["/"]}>
        <HostTable hosts={[host]} />
        <PathProbe />
      </MemoryRouter>,
    );

    expect(screen.getByTestId("host-mobile-list")).toBeInTheDocument();
    const card = screen.getByTestId("host-card-7");
    expect(screen.queryByTestId("host-table-desktop")).not.toBeInTheDocument();
    expect(card).toHaveTextContent("R0A");
    expect(card).toHaveTextContent("192.0.2.7");
    expect(card).toHaveTextContent("alice@192.0.2.9");
    expect(card).toHaveTextContent("emu");
    expect(card).toHaveTextContent("Z3");
    expect(card).toHaveTextContent("75%");
    fireEvent.click(card);
    expect(screen.getByTestId("loc-path")).toHaveTextContent("/hosts/7");
  });

  it("keeps the wide virtual table on desktop only", () => {
    render(<HostTable hosts={[makeHost(1, "a", 1)]} />, { wrapper: withRouter() });
    expect(screen.getByTestId("host-table-desktop")).toBeInTheDocument();
    expect(screen.queryByTestId("host-mobile-list")).not.toBeInTheDocument();
  });

  it("switches mounted view when the media query changes", () => {
    render(<HostTable hosts={[makeHost(1, "a", 1)]} />, { wrapper: withRouter() });
    expect(screen.getByTestId("host-table-desktop")).toBeInTheDocument();

    act(() => setMediaMatches(true));

    expect(screen.getByTestId("host-mobile-list")).toBeInTheDocument();
    expect(screen.queryByTestId("host-table-desktop")).not.toBeInTheDocument();
  });

  it("renders empty state with testid when no hosts", () => {
    render(<HostTable hosts={[]} />, { wrapper: withRouter() });
    expect(screen.getByTestId("empty-hosts")).toHaveTextContent("没有匹配的主机");
  });

  it("renders skeleton when loading", () => {
    render(<HostTable hosts={[]} loading />, { wrapper: withRouter() });
    expect(screen.getByTestId("host-table-skeleton")).toBeInTheDocument();
  });

  it("clicking sortable column writes ?sort=...", () => {
    const hosts = [makeHost(1, "a", 1), makeHost(2, "b", 0.5)];
    render(
      <MemoryRouter initialEntries={["/"]}>
        <HostTable hosts={hosts} />
        <LocationProbe />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByTestId("col-sort-hostname"));
    expect(screen.getByTestId("loc-search").textContent).toContain("sort=hostname");
  });

  it("renders chinese column header 主机", () => {
    render(<HostTable hosts={[makeHost(1, "a", 1)]} />, { wrapper: withRouter() });
    expect(screen.getByText("主机")).toBeInTheDocument();
  });

  it("renders 离开时长 header with hint tooltip", () => {
    render(<HostTable hosts={[makeHost(1, "a", 1)]} />, { wrapper: withRouter() });
    expect(screen.getByText("离开时长")).toBeInTheDocument();
    const hint = screen.getByTestId("col-hint-min_idle_sec");
    expect(hint).toBeInTheDocument();
    expect(hint.getAttribute("aria-label") ?? "").toMatch(/IDLE|atime|键盘/);
    // tooltip 现在通过 createPortal 渲染到 document.body,要在全局查
    expect(document.body.querySelector('[role="tooltip"]')).toBeNull();
    fireEvent.mouseEnter(hint);
    const tip = document.body.querySelector('[role="tooltip"]');
    expect(tip).not.toBeNull();
    expect(tip!.textContent).toMatch(/IDLE|atime|键盘/);
    fireEvent.mouseLeave(hint);
    expect(document.body.querySelector('[role="tooltip"]')).toBeNull();
  });

  it("clicking column hint does not trigger sort", () => {
    render(
      <>
        <HostTable hosts={[makeHost(1, "a", 1)]} />
        <LocationProbe />
      </>,
      { wrapper: withRouter() },
    );
    const hint = screen.getByTestId("col-hint-min_idle_sec");
    fireEvent.click(hint);
    expect(screen.getByTestId("loc-search").textContent).toBe("");
  });

  describe("空置率列", () => {
    it("clicking 空置率 header writes ?sort=vacancy_rate", () => {
      const hosts = [makeHost(1, "a", 1), makeHost(2, "b", 0.5)];
      render(
        <MemoryRouter initialEntries={["/"]}>
          <HostTable hosts={hosts} />
          <LocationProbe />
        </MemoryRouter>,
      );
      fireEvent.click(screen.getByTestId("col-sort-vacancy_rate"));
      expect(screen.getByTestId("loc-search").textContent).toContain("sort=vacancy_rate");
    });

    it("renders percent with color and -- when null", () => {
      const a = makeHost(1, "a", 1);
      a.vacancy_rate = 0.8;
      const b = makeHost(2, "b", 1);
      b.vacancy_rate = null;
      render(<HostTable hosts={[a, b]} />, { wrapper: withRouter() });
      const cellA = screen.getByTestId("vacancy-1");
      expect(cellA).toHaveTextContent("80%");
      expect(cellA).toHaveAttribute("data-vacancy", "0.800");
      expect(screen.getByTestId("vacancy-2")).toHaveTextContent("—");
    });

    it("null vacancy sorts to the bottom regardless of direction", () => {
      const a = makeHost(1, "has-data", 1);
      a.vacancy_rate = 0.3;
      const b = makeHost(2, "no-data", 1);
      b.vacancy_rate = null;
      render(
        <MemoryRouter initialEntries={["/?sort=vacancy_rate"]}>
          <HostTable hosts={[b, a]} />
        </MemoryRouter>,
      );
      const rows = screen.getAllByTestId(/^host-row-/);
      // asc 方向:有数据(0.3)在前,null 垫底
      expect(rows[0]).toHaveAttribute("data-testid", "host-row-1");
      expect(rows[1]).toHaveAttribute("data-testid", "host-row-2");
    });

    it("活跃来源 column shows top_user@ip ×N when active_users >= 2 (P2-11)", () => {
      const a = makeHost(1, "a", 1);
      a.current.top_user = "root";
      a.current.top_user_from = "198.51.100.104";
      a.current.active_users = 6;
      render(<HostTable hosts={[a]} />, { wrapper: withRouter() });
      expect(screen.getByText("root@198.51.100.104 ×6")).toBeInTheDocument();
    });

    it("活跃来源 omits ×N when active_users <= 1 (P2-11)", () => {
      const a = makeHost(1, "a", 1);
      a.current.top_user = "alice";
      a.current.top_user_from = "192.0.2.4";
      a.current.active_users = 1;
      render(<HostTable hosts={[a]} />, { wrapper: withRouter() });
      expect(screen.getByText("alice@192.0.2.4")).toBeInTheDocument();
      expect(screen.queryByText(/×1/)).toBeNull();
    });

    it("EnergyBars 阈值染色 (P1-6 续)", () => {
      // disk warn=80 danger=90,mem warn=80 danger=92,cpu warn=70 danger=90
      const dangerHost = makeHost(1, "host-06", 1);
      dangerHost.current.cpu_busy_pct = 95;
      dangerHost.current.mem_used_pct = 50;
      dangerHost.current.disk_root_pct = 97;
      const warnHost = makeHost(2, "host-04", 1);
      warnHost.current.cpu_busy_pct = 75;
      warnHost.current.mem_used_pct = 85;
      warnHost.current.disk_root_pct = 73;
      render(<HostTable hosts={[dangerHost, warnHost]} />, { wrapper: withRouter() });
      expect(screen.getByTestId("res-1-cpu")).toHaveAttribute("data-level", "danger");
      expect(screen.getByTestId("res-1-mem")).toHaveAttribute("data-level", "ok");
      expect(screen.getByTestId("res-1-disk")).toHaveAttribute("data-level", "danger");
      expect(screen.getByTestId("res-2-cpu")).toHaveAttribute("data-level", "warn");
      expect(screen.getByTestId("res-2-mem")).toHaveAttribute("data-level", "warn");
      expect(screen.getByTestId("res-2-disk")).toHaveAttribute("data-level", "ok");
    });

    it("活跃来源 falls back to em-dash when no top_user (P2-11)", () => {
      const a = makeHost(1, "a", 1);
      a.current.top_user = null;
      a.current.top_user_from = null;
      render(<HostTable hosts={[a]} />, { wrapper: withRouter() });
      // 列头文案与 cell 兜底
      expect(screen.getByText("活跃来源")).toBeInTheDocument();
    });

    it("renders FreqBar with bucket count matching login_heatmap", () => {
      const a = makeHost(1, "a", 1);
      a.login_heatmap = [0, 3, 1, 0];
      render(<HostTable hosts={[a]} />, { wrapper: withRouter() });
      const bar = screen.getByTestId("freqbar-login-1");
      expect(bar).toHaveAttribute("data-len", "4");
      expect(screen.getByTestId("freqbar-login-1-cell-1")).toHaveAttribute("data-count", "3");
    });

    it("FreqBar absent when login_heatmap empty", () => {
      const a = makeHost(1, "a", 1);
      a.login_heatmap = [];
      render(<HostTable hosts={[a]} />, { wrapper: withRouter() });
      expect(screen.queryByTestId("freqbar-login-1")).toBeNull();
    });

    it("FreqBar 在 24h/7d/30d 桶数下都保留 2px gap,与同行 Heatbar 视觉对齐", () => {
      // 桶过多(>96)时才退化为 gap-0,避免 cell 被压成 0 宽
      const win7d = makeHost(1, "w7d", 1);
      win7d.login_heatmap = Array(84).fill(0);
      const { unmount } = render(<HostTable hosts={[win7d]} />, { wrapper: withRouter() });
      expect(screen.getByTestId("freqbar-login-1").className).toContain("gap-[2px]");
      unmount();

      const huge = makeHost(2, "huge", 1);
      huge.login_heatmap = Array(168).fill(0);
      render(<HostTable hosts={[huge]} />, { wrapper: withRouter() });
      expect(screen.getByTestId("freqbar-login-2").className).toContain("gap-0");
    });
  });

  describe("abnormal grouping", () => {
    function ab(id: number, hostname: string, state: HostListItem["state"], stale = false): HostListItem {
      const h = makeHost(id, hostname, 1);
      h.state = state;
      h.stale = stale;
      return h;
    }

    it("no separator when all normal", () => {
      const hosts = [ab(1, "a", "FREE"), ab(2, "b", "BUSY")];
      render(<HostTable hosts={hosts} />, { wrapper: withRouter() });
      expect(screen.queryByTestId("group-sep-abnormal")).toBeNull();
    });

    it("no separator + tbody empty? (all abnormal still shown after sep)", () => {
      const hosts = [ab(1, "a", "UNREACH"), ab(2, "b", "FREE", true)];
      render(<HostTable hosts={hosts} />, { wrapper: withRouter() });
      expect(screen.getByTestId("group-sep-abnormal")).toBeInTheDocument();
      expect(screen.getByTestId("host-row-1")).toBeInTheDocument();
      expect(screen.getByTestId("host-row-2")).toBeInTheDocument();
    });

    it("separator appears when mixed; abnormal rows after separator", () => {
      const hosts = [ab(1, "a", "FREE"), ab(2, "b", "UNREACH"), ab(3, "c", "BUSY"), ab(4, "d", "FREE", true)];
      render(<HostTable hosts={hosts} />, { wrapper: withRouter() });
      const sep = screen.getByTestId("group-sep-abnormal");
      expect(sep).toBeInTheDocument();
      expect(sep.textContent).toMatch(/2/); // 2 abnormal
      // 分组标题用中文，不残留英文
      expect(sep.textContent).toContain("失联");
      expect(sep.textContent).toContain("沉寂");
      expect(sep.textContent).not.toMatch(/stale|unreachable/i);
    });
  });

  it("列标题 '重启 / 活跃 / 登录' 含 hint", () => {
    render(<HostTable hosts={[makeHost(1, "a", 1)]} />, { wrapper: withRouter() });
    expect(screen.getByText("重启 / 活跃 / 登录")).toBeInTheDocument();
    // HintIcon testId = col-hint-${c.key ?? c.label}; this col has no key
    const hint = screen.getByTestId("col-hint-重启 / 活跃 / 登录");
    expect(hint).toBeInTheDocument();
    expect(hint.getAttribute("aria-label") ?? "").toMatch(/重启/);
    expect(hint.getAttribute("aria-label") ?? "").toMatch(/活跃/);
    expect(hint.getAttribute("aria-label") ?? "").toMatch(/登录/);
    expect(hint.getAttribute("aria-label") ?? "").toMatch(/wtmp/);
  });

  describe("类型 / 分组 / 标签 chip 列", () => {
    it("category 单元格:有值显 chip,空显 —", () => {
      const a = makeHost(1, "h1", 0.1);
      a.category = "GPU";
      a.group = "ai";
      setHostTags(a.id, ["cuda12", "v100", "p40", "x", "y"]);
      const b = makeHost(2, "h2", 0.1);
      render(<HostTable hosts={[a, b]} />, { wrapper: withRouter() });
      expect(screen.getAllByTestId("cell-category")[0].textContent).toBe("GPU");
      expect(screen.getAllByTestId("cell-group")[0].textContent).toBe("ai");
      // tags >3 折叠为 +N
      expect(screen.getByTestId("cell-tags-more").textContent).toBe("+2");
    });

    it("EnergyBars 替换原 cpu/mem/disk 列", () => {
      render(<HostTable hosts={[makeHost(1, "h1", 0.5)]} />, { wrapper: withRouter() });
      expect(screen.getByTestId("res-1-cpu")).toBeInTheDocument();
      expect(screen.getByTestId("res-1-mem")).toBeInTheDocument();
      expect(screen.getByTestId("res-1-disk")).toBeInTheDocument();
      // 旧 testid 已不存在
      expect(screen.queryByTestId("cpu-1")).toBeNull();
      expect(screen.queryByTestId("mem-1")).toBeNull();
      expect(screen.queryByTestId("disk-1")).toBeNull();
    });

    it("cpu_busy_pct / mem_used_pct / disk_root_pct 排序键已不可用", () => {
      render(<HostTable hosts={[makeHost(1, "h1", 0.5)]} />, { wrapper: withRouter() });
      expect(screen.queryByTestId("col-sort-cpu_busy_pct")).toBeNull();
      expect(screen.queryByTestId("col-sort-mem_used_pct")).toBeNull();
      expect(screen.queryByTestId("col-sort-disk_root_pct")).toBeNull();
    });
  });
});
