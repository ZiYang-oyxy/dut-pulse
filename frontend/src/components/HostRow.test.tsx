import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { HostRow } from "./HostRow";
import { addTag, loadHostTags, setHostTags } from "../lib/localStore";
import type { HostListItem } from "../types";

const HOST: HostListItem = {
  id: 1,
  hostname: "h1",
  ssh_target: "root@1",
  category: null,
  group: null,
  tags: [],
  state: "FREE",
  stale: false,
  current: {
    load_ratio: null,
    load_5m: null,
    nproc: null,
    active_users: null,
    min_idle_sec: null,
    top_user: null,
    top_user_from: null,
    disk_root_pct: null,
    cpu_busy_pct: null,
    mem_used_pct: null,
    last_login_ts: null,
  },
  heatmap: ["FREE", "FREE", "FREE"],
  vacancy_rate: 1,
  login_heatmap: [0, 1, 2],
  reboot_heatmap: [0, 0, 1],
};

function makeHost(overrides: Partial<HostListItem> = {}): HostListItem {
  return { ...HOST, ...overrides, current: { ...HOST.current, ...overrides.current } };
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
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: createMemoryStorage(),
  });
  window.localStorage.clear();
});

function wrap(host: HostListItem) {
  return render(
    <MemoryRouter>
      <table>
        <tbody>
          <HostRow host={host} window="24h" />
        </tbody>
      </table>
    </MemoryRouter>,
  );
}

function LocationProbe({ onChange }: { onChange: (path: string) => void }) {
  const location = useLocation();
  onChange(location.pathname);
  return null;
}

function wrapWithNavigationProbe(host: HostListItem, onChange: (path: string) => void) {
  return render(
    <MemoryRouter initialEntries={["/"]}>
      <Routes>
        <Route
          path="*"
          element={
            <>
              <LocationProbe onChange={onChange} />
              <table>
                <tbody>
                  <HostRow host={host} window="24h" />
                </tbody>
              </table>
            </>
          }
        />
      </Routes>
    </MemoryRouter>,
  );
}

describe("HostRow 三层布局", () => {
  it("DOM 顺序:reboot → 活跃 → 登录", () => {
    wrap(HOST);
    const reboot = screen.getByTestId("freqbar-reboot-1");
    const heat = screen.getByTestId("heatbar-1");
    const login = screen.getByTestId("freqbar-login-1");
    // reboot 在 heat 之前
    expect(
      reboot.compareDocumentPosition(heat) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    // heat 在 login 之前
    expect(
      heat.compareDocumentPosition(login) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("hover reboot cell 弹出 '重启 N 次' tooltip", async () => {
    const user = userEvent.setup();
    wrap(HOST);
    const rebootBar = screen.getByTestId("freqbar-reboot-1");
    // 找到 reboot bar 内最后一个 cell(count=1)
    const cells = rebootBar.querySelectorAll("[data-testid^='freqbar-reboot-1-cell-']");
    expect(cells.length).toBe(3);
    const lastCell = cells[cells.length - 1] as HTMLElement;
    await user.hover(lastCell);
    expect(await screen.findByText(/重启/)).toBeInTheDocument();
    expect(screen.getByText(/1\s*次/)).toBeInTheDocument();
  });

  it("reboot_heatmap 为空数组时不渲染该条", () => {
    wrap({ ...HOST, reboot_heatmap: [] });
    expect(screen.queryByTestId("freqbar-reboot-1")).toBeNull();
    // 但 login / activity 仍渲染
    expect(screen.getByTestId("heatbar-1")).toBeInTheDocument();
    expect(screen.getByTestId("freqbar-login-1")).toBeInTheDocument();
  });

  it("reboot_heatmap 缺失(undefined)不渲染该条", () => {
    const noReboot = { ...HOST };
    delete (noReboot as { reboot_heatmap?: number[] }).reboot_heatmap;
    wrap(noReboot);
    expect(screen.queryByTestId("freqbar-reboot-1")).toBeNull();
  });

  it("hover 混合状态桶显示 dist 分布(占用 / 在用 / 空闲)", async () => {
    const user = userEvent.setup();
    const mixed: HostListItem = {
      ...HOST,
      heatmap: [
        "FREE",
        // 中间桶混合多状态:BUSY 6 + FREE 4
        { dom: "BUSY", dist: { BUSY: 6, FREE: 4 } },
        "FREE",
      ],
    };
    wrap(mixed);
    const cells = screen
      .getByTestId("heatbar-1")
      .querySelectorAll("[data-testid^='heatbar-1-cell-']");
    expect(cells.length).toBe(3);
    await user.hover(cells[1] as HTMLElement);
    // 主行展示 dom + 总采样
    expect(await screen.findByText(/共 10 采样/)).toBeInTheDocument();
    // 分布块展示两条:占用 6 次 60% / 空闲 4 次 40%
    expect(screen.getByText(/6 次.*60%/)).toBeInTheDocument();
    expect(screen.getByText(/4 次.*40%/)).toBeInTheDocument();
  });

  it("hover 单状态桶 tooltip 不带 dist 块", async () => {
    const user = userEvent.setup();
    wrap(HOST);
    const cells = screen
      .getByTestId("heatbar-1")
      .querySelectorAll("[data-testid^='heatbar-1-cell-']");
    await user.hover(cells[0] as HTMLElement);
    // 等 tooltip 出来(主行有 "活跃" 文案);此时应不含 "共 N 采样"
    await screen.findByText("活跃");
    expect(screen.queryByText(/共 \d+ 采样/)).toBeNull();
  });

  it("标签列渲染本地标签而不是后端 tags 字段", () => {
    setHostTags(42, ["调试中"]);
    wrap(makeHost({ id: 42, tags: ["后端的"] }));

    expect(screen.getByTestId("cell-tags")).toHaveTextContent("调试中");
    expect(screen.queryByText(/后端的/)).toBeNull();
  });

  it("外部更新本地标签后刷新当前行标签列", async () => {
    wrap(makeHost({ id: 8, tags: [] }));

    act(() => setHostTags(8, ["a"]));

    expect(await screen.findByTestId("cell-tags")).toHaveTextContent("a");
  });

  it("点击 hover 铅笔打开标签编辑器，关闭后可再次打开", async () => {
    const user = userEvent.setup();
    addTag("调试中");
    wrap(makeHost({ id: 7 }));

    await user.hover(screen.getByTestId("host-row-7"));
    await user.click(screen.getByTestId("tag-edit-7"));
    expect(screen.getByTestId("tag-editor")).toBeInTheDocument();

    fireEvent.mouseDown(document.body);
    expect(screen.queryByTestId("tag-editor")).toBeNull();

    await user.click(screen.getByTestId("tag-edit-7"));
    expect(screen.getByTestId("tag-editor")).toBeInTheDocument();
  });

  it("点击铅笔和编辑器内部不会触发行导航", async () => {
    const user = userEvent.setup();
    const onLocationChange = vi.fn();
    addTag("调试中");
    wrapWithNavigationProbe(makeHost({ id: 7 }), onLocationChange);

    await user.click(screen.getByTestId("tag-edit-7"));
    await user.click(screen.getByTestId("tag-editor"));

    expect(onLocationChange).toHaveBeenLastCalledWith("/");
    expect(onLocationChange).not.toHaveBeenCalledWith("/hosts/7");
  });

  it("在标签编辑器新建标签按 Enter 不会触发行导航", async () => {
    const user = userEvent.setup();
    const onLocationChange = vi.fn();
    wrapWithNavigationProbe(makeHost({ id: 7 }), onLocationChange);

    await user.click(screen.getByTestId("tag-edit-7"));
    await user.type(screen.getByRole("textbox", { name: "新建标签" }), "x{enter}");

    expect(loadHostTags()[7]).toEqual(["x"]);
    expect(screen.getByTestId("tag-editor")).toBeInTheDocument();
    expect(onLocationChange).toHaveBeenLastCalledWith("/");
    expect(onLocationChange).not.toHaveBeenCalledWith("/hosts/7");
  });
});

describe("HostRow 预约叠加", () => {
  const nowSec = Math.floor(Date.now() / 1000);

  // 24h 窗口 bucket_sec=3600;3 桶数组最后一桶覆盖 [now-3600, now)。
  function reservedHost(overrides: Partial<HostListItem> = {}): HostListItem {
    return makeHost({
      id: 5,
      overlay: {
        marker: true,
        marker_label: "alice.zhang",
        marker_tooltip: "ada3_soc · 至 07-16 12:00",
        entries: [
          {
            start_ts: nowSec - 1800,
            end_ts: nowSec - 600,
            label: "alice.zhang",
            detail: "ada3_soc",
          },
        ],
      },
      ...overrides,
    });
  }

  it("被预约覆盖的活跃桶叠紫点", () => {
    wrap(reservedHost());
    // 最后一桶 idx=2 应带预约点
    expect(screen.getByTestId("heatbar-5-resv-2")).toBeInTheDocument();
    // 未被覆盖的桶无点
    expect(screen.queryByTestId("heatbar-5-resv-0")).toBeNull();
  });

  it("无 overlay 时活跃桶不叠任何点", () => {
    wrap(makeHost({ id: 5 }));
    expect(screen.queryByTestId("heatbar-5-resv-0")).toBeNull();
    expect(screen.queryByTestId("heatbar-5-resv-2")).toBeNull();
  });

  it("hover 被预约的活跃桶,tooltip 追加预约人", async () => {
    const user = userEvent.setup();
    // entry 的 label 与 marker_label 用不同名字,验证 tooltip 取自 entry。
    wrap(
      reservedHost({
        overlay: {
          marker: true,
          marker_label: "alice.zhang",
          marker_tooltip: "ada3_soc · 至 07-16 12:00",
          entries: [
            {
              start_ts: nowSec - 1800,
              end_ts: nowSec - 600,
              label: "carol.entry",
              detail: "ada3_soc",
            },
          ],
        },
      }),
    );
    const cell = screen.getByTestId("heatbar-5-cell-2");
    await user.hover(cell);
    const tip = await screen.findByTestId("cell-tooltip");
    expect(tip).toHaveTextContent("预约");
    expect(tip).toHaveTextContent("carol.entry");
    expect(tip).toHaveTextContent("ada3_soc");
  });

  it("marker=true 时活跃来源列覆盖成预约人 + icon", () => {
    wrap(
      reservedHost({
        current: { ...HOST.current, top_user: "bob", top_user_from: "192.0.2.1" },
      }),
    );
    const cell = screen.getByTestId("reserve-user-5");
    expect(cell).toHaveTextContent("alice.zhang");
    expect(cell).toHaveAttribute("title", "ada3_soc · 至 07-16 12:00");
    // 当前登录用户 bob 被完全覆盖
    expect(screen.queryByText(/bob/)).toBeNull();
  });

  it("marker=false 时活跃来源列维持当前登录用户", () => {
    wrap(
      makeHost({
        id: 5,
        current: { ...HOST.current, top_user: "bob", top_user_from: "192.0.2.1" },
        overlay: { marker: false, entries: [] },
      }),
    );
    expect(screen.queryByTestId("reserve-user-5")).toBeNull();
    expect(screen.getByText(/bob@192\.0\.2\.1/)).toBeInTheDocument();
  });
});
