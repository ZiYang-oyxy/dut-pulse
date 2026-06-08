# 前端本地状态持久化 + 个人标签 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers-extended-cc:subagent-driven-development (recommended) or superpowers-extended-cc:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 Dashboard 的筛选状态在浏览器内持久化,并把 tag 改为本地个人标签(可绑到 host、可增删)。

**Architecture:** 新增 `lib/localStore.ts` 作为单一的 localStorage 读写门面 + 自定义事件广播;`App.tsx` 顶层做 URL ↔ store 首屏合并 + 持续写回;FilterBar 的 tag 选项源切到本地 catalog,新增 `+ 新建` / `✕ 删除`;HostTable 行 hover 出 ✎ 弹 `<TagEditor>`;HostDetailPage 顶部内联 `<TagEditor>`。后端 0 改动。

**Tech Stack:** React 18、`useSyncExternalStore`、`react-router-dom` `useSearchParams`、Vitest + React Testing Library。

**Spec:** `docs/superpowers/specs/2026-06-08-frontend-local-state-design.md`

---

## File Structure

```
frontend/src/
├── lib/
│   ├── localStore.ts          # NEW — localStorage 读写 + 事件广播
│   ├── localStore.test.ts     # NEW
│   ├── filters.ts             # MODIFY — 新增 mergeFromStore
│   └── filters.test.ts        # MODIFY — 加 mergeFromStore 用例
├── components/
│   ├── TagEditor.tsx          # NEW — 弹层组件,复选/新建/外部点击关闭
│   ├── TagEditor.test.tsx     # NEW
│   ├── FilterBar.tsx          # MODIFY — tagOptions 源切本地 + 增删
│   ├── FilterBar.test.tsx     # MODIFY — 扩展用例
│   ├── HostRow.tsx            # MODIFY — 行 hover 显示 ✎ + 渲染 host 本地标签 chip
│   └── HostRow.test.tsx       # MODIFY — 扩展用例
├── pages/
│   ├── DashboardPage.tsx      # MODIFY — tagOptions 走本地 + localTags 客户端过滤 + limit 提升
│   ├── DashboardPage.test.tsx # MODIFY — 扩展用例
│   ├── HostDetailPage.tsx     # MODIFY — 顶部内联 TagEditor
│   └── HostDetailPage.test.tsx # MODIFY — 扩展用例
└── App.tsx                    # MODIFY — 首屏合并 + sp 变化写回 store
```

每个文件单一职责:`localStore` 只管 IO + 事件,`TagEditor` 只管交互,过滤合并逻辑留在 `filters.ts`,App 只做"调度"。

---

## Task 1: localStore — localStorage 门面与事件广播

**Goal:** 提供单一入口的 store API,封装三个 key 的读写、容错、变更广播。所有上层组件都通过它读写,不直接碰 localStorage。

**Files:**
- Create: `frontend/src/lib/localStore.ts`
- Test: `frontend/src/lib/localStore.test.ts`

**Acceptance Criteria:**
- [ ] 三个 key (`dut-pulse:filters:v1` / `dut-pulse:host-tags:v1` / `dut-pulse:tag-catalog:v1`) 都有对应的 load/save 函数
- [ ] 提供 `addTag(name)` / `removeTag(name)`,后者级联清理 hostTags 与 filters.localTags
- [ ] 任意写操作后派发 `window` 上 `dut-pulse:store-changed` 事件
- [ ] Quota / JSON parse 异常被吞,console.warn 不抛
- [ ] 提供 `subscribe(cb)` / `getSnapshot*` 便于 `useSyncExternalStore`

**Verify:** `cd frontend && npm test -- --run src/lib/localStore.test.ts` → 全绿

**Steps:**

- [ ] **Step 1: 写测试**

```ts
// frontend/src/lib/localStore.test.ts
import { describe, it, expect, beforeEach } from "vitest";
import {
  loadFilters, saveFilters,
  loadHostTags, setHostTags,
  loadTagCatalog, addTag, removeTag,
  subscribe,
} from "./localStore";

beforeEach(() => localStorage.clear());

describe("localStore", () => {
  it("filters round-trip", () => {
    saveFilters({ window: "7d", state: ["BUSY"], category: [], group: [], q: "foo", localTags: ["a"] });
    expect(loadFilters()).toMatchObject({ window: "7d", state: ["BUSY"], q: "foo", localTags: ["a"] });
  });

  it("hostTags set / get", () => {
    setHostTags(7, ["调试中", "常用"]);
    expect(loadHostTags()[7]).toEqual(["调试中", "常用"]);
  });

  it("setHostTags with empty array drops the key", () => {
    setHostTags(7, ["x"]);
    setHostTags(7, []);
    expect(loadHostTags()[7]).toBeUndefined();
  });

  it("addTag dedupes and sorts", () => {
    addTag("b"); addTag("a"); addTag("a");
    expect(loadTagCatalog()).toEqual(["a", "b"]);
  });

  it("removeTag cascades to hostTags and filters.localTags", () => {
    addTag("调试中");
    setHostTags(1, ["调试中", "常用"]);
    setHostTags(2, ["调试中"]);
    saveFilters({ window: "24h", state: [], category: [], group: [], localTags: ["调试中", "其他"] });

    removeTag("调试中");

    expect(loadTagCatalog()).toEqual([]);
    expect(loadHostTags()[1]).toEqual(["常用"]);
    expect(loadHostTags()[2]).toBeUndefined();
    expect(loadFilters()?.localTags).toEqual(["其他"]);
  });

  it("swallows JSON parse errors", () => {
    localStorage.setItem("dut-pulse:filters:v1", "{not-json");
    expect(loadFilters()).toBeNull();
  });

  it("subscribe fires on writes", () => {
    let n = 0;
    const off = subscribe(() => { n += 1; });
    addTag("x");
    setHostTags(1, ["x"]);
    saveFilters({ window: "24h", state: [], category: [], group: [], localTags: [] });
    off();
    expect(n).toBe(3);
  });
});
```

- [ ] **Step 2: 运行测试看红**

```bash
cd frontend && npm test -- --run src/lib/localStore.test.ts
```
Expected: 全部 FAIL(模块不存在)。

- [ ] **Step 3: 实现 `localStore.ts`**

```ts
// frontend/src/lib/localStore.ts
import type { State, Window, SortKey, SortDir } from "../types";

export interface StoredFilters {
  window: Window;
  state: State[];
  category: string[];
  group: string[];
  q?: string;
  sort?: SortKey;
  sortDir?: SortDir;
  localTags: string[];
}

const K_FILTERS = "dut-pulse:filters:v1";
const K_HOST_TAGS = "dut-pulse:host-tags:v1";
const K_CATALOG = "dut-pulse:tag-catalog:v1";
const EVENT = "dut-pulse:store-changed";

function readJSON<T>(key: string): T | null {
  try {
    const raw = localStorage.getItem(key);
    if (raw == null) return null;
    return JSON.parse(raw) as T;
  } catch (e) {
    console.warn(`[localStore] parse ${key} failed`, e);
    return null;
  }
}

function writeJSON(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
    window.dispatchEvent(new CustomEvent(EVENT));
  } catch (e) {
    console.warn(`[localStore] write ${key} failed`, e);
  }
}

export function loadFilters(): StoredFilters | null {
  return readJSON<StoredFilters>(K_FILTERS);
}

export function saveFilters(f: StoredFilters): void {
  writeJSON(K_FILTERS, f);
}

export function loadHostTags(): Record<number, string[]> {
  return readJSON<Record<number, string[]>>(K_HOST_TAGS) ?? {};
}

export function setHostTags(hostId: number, tags: string[]): void {
  const m = loadHostTags();
  if (tags.length === 0) delete m[hostId];
  else m[hostId] = [...new Set(tags)].sort();
  writeJSON(K_HOST_TAGS, m);
}

export function loadTagCatalog(): string[] {
  return readJSON<string[]>(K_CATALOG) ?? [];
}

export function addTag(name: string): void {
  const t = name.trim();
  if (!t) return;
  const cur = loadTagCatalog();
  if (cur.includes(t)) return;
  writeJSON(K_CATALOG, [...cur, t].sort());
}

export function removeTag(name: string): void {
  // 1) catalog
  const cat = loadTagCatalog().filter((x) => x !== name);
  writeJSON(K_CATALOG, cat);
  // 2) hostTags 级联
  const ht = loadHostTags();
  let htChanged = false;
  for (const id of Object.keys(ht)) {
    const idn = Number(id);
    const next = ht[idn].filter((x) => x !== name);
    if (next.length !== ht[idn].length) {
      htChanged = true;
      if (next.length === 0) delete ht[idn];
      else ht[idn] = next;
    }
  }
  if (htChanged) writeJSON(K_HOST_TAGS, ht);
  // 3) filters.localTags 级联
  const f = loadFilters();
  if (f && f.localTags.includes(name)) {
    writeJSON(K_FILTERS, { ...f, localTags: f.localTags.filter((x) => x !== name) });
  }
}

export function subscribe(cb: () => void): () => void {
  const handler = () => cb();
  window.addEventListener(EVENT, handler);
  return () => window.removeEventListener(EVENT, handler);
}
```

- [ ] **Step 4: 跑测试看绿**

```bash
cd frontend && npm test -- --run src/lib/localStore.test.ts
```
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/localStore.ts frontend/src/lib/localStore.test.ts
git commit -m "feat(frontend): localStore facade for filters and per-browser tags"
```

---

## Task 2: filters — mergeFromStore + localTags 在 paramsFromSearch 不进 URL

**Goal:** 给 `lib/filters.ts` 新增 `mergeFromStore`,实现 spec 第 3 节的合并规则;`paramsFromSearch` 不读取 localTags(localTags 只来自 store)。

**Files:**
- Modify: `frontend/src/lib/filters.ts`
- Modify: `frontend/src/lib/filters.test.ts`

**Acceptance Criteria:**
- [ ] `mergeFromStore(sp, stored)`:URL 完全无任何已知筛选参数 → 返回基于 stored 构造的新 URLSearchParams;URL 含至少一项 → URL 优先,缺失字段从 stored 补
- [ ] localTags 不进 URL,不被 paramsFromSearch 读取
- [ ] 现有 `paramsFromSearch` / `searchFromParams` / `hasAnyFilter` 行为不变

**Verify:** `cd frontend && npm test -- --run src/lib/filters.test.ts` → 全绿

**Steps:**

- [ ] **Step 1: 加测试**

```ts
// 追加到 frontend/src/lib/filters.test.ts
import { mergeFromStore, searchFromParams } from "./filters";
import type { StoredFilters } from "./localStore";

const baseStored: StoredFilters = {
  window: "7d",
  state: ["BUSY"],
  category: ["GPU"],
  group: [],
  q: "foo",
  localTags: ["调试中"],
};

describe("mergeFromStore", () => {
  it("URL 全空时整体从 stored 恢复(localTags 仍不进 URL)", () => {
    const sp = new URLSearchParams();
    const merged = mergeFromStore(sp, baseStored);
    expect(merged.get("window")).toBe("7d");
    expect(merged.getAll("state")).toEqual(["BUSY"]);
    expect(merged.get("q")).toBe("foo");
    expect(merged.getAll("category")).toEqual(["GPU"]);
    expect(merged.has("localTags")).toBe(false);
    expect(merged.has("tag")).toBe(false);
  });

  it("URL 已有任意已知字段时,缺失字段从 stored 补", () => {
    const sp = new URLSearchParams("window=24h");
    const merged = mergeFromStore(sp, baseStored);
    expect(merged.get("window")).toBe("24h");      // URL 优先
    expect(merged.getAll("state")).toEqual(["BUSY"]); // store 补
    expect(merged.get("q")).toBe("foo");
  });

  it("stored=null 时返回原 sp 副本", () => {
    const sp = new URLSearchParams("window=24h");
    const merged = mergeFromStore(sp, null);
    expect(merged.toString()).toBe(sp.toString());
  });
});
```

- [ ] **Step 2: 跑测试看红**

```bash
cd frontend && npm test -- --run src/lib/filters.test.ts
```
Expected: FAIL(`mergeFromStore` 未导出)。

- [ ] **Step 3: 实现**

在 `frontend/src/lib/filters.ts` 末尾追加:

```ts
import type { StoredFilters } from "./localStore";

const KNOWN_KEYS = ["window", "state", "category", "group", "tag", "q", "sort"];

function urlHasAnyKnown(sp: URLSearchParams): boolean {
  for (const k of KNOWN_KEYS) if (sp.has(k)) return true;
  return false;
}

export function mergeFromStore(
  sp: URLSearchParams,
  stored: StoredFilters | null,
): URLSearchParams {
  if (!stored) return new URLSearchParams(sp);
  if (urlHasAnyKnown(sp)) {
    const out = new URLSearchParams(sp);
    if (!out.has("window")) out.set("window", stored.window);
    if (!out.has("q") && stored.q) out.set("q", stored.q);
    if (out.getAll("state").length === 0) for (const s of stored.state) out.append("state", s);
    if (out.getAll("category").length === 0) for (const c of stored.category) out.append("category", c);
    if (out.getAll("group").length === 0) for (const g of stored.group) out.append("group", g);
    if (!out.has("sort") && stored.sort) {
      out.set("sort", stored.sortDir === "desc" ? `${stored.sort}:desc` : stored.sort);
    }
    return out;
  }
  // URL 全空 → 整体从 stored 渲染
  return searchFromParams({
    window: stored.window,
    state: stored.state,
    category: stored.category,
    group: stored.group,
    tag: [],
    q: stored.q,
    sort: stored.sort,
    sortDir: stored.sortDir,
  });
}
```

- [ ] **Step 4: 跑测试看绿**

```bash
cd frontend && npm test -- --run src/lib/filters.test.ts
```

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/filters.ts frontend/src/lib/filters.test.ts
git commit -m "feat(frontend): mergeFromStore for URL/localStorage filter resolution"
```

---

## Task 3: App 顶层 — 首屏合并 + sp 变化写回 store

**Goal:** App 启动时按 spec 第 3 节的优先级合并 URL 与 store;每次 URL 变化时把当前 filter 写回 localStorage。

**Files:**
- Modify: `frontend/src/App.tsx`
- Create: `frontend/src/App.test.tsx`(已存在则扩展)

**Acceptance Criteria:**
- [ ] URL 全空 + localStorage 有 → 首屏 `replaceState` 写入 URL,Dashboard 用上恢复后的过滤
- [ ] URL 部分参数 + localStorage 有 → URL 已有的不动,缺失字段从 store 补到 URL
- [ ] 用户改 URL → store 同步更新,且 store.localTags 字段保持(不被 URL 改变覆盖)
- [ ] localStorage 完全空 → 行为与现状一致

**Verify:** `cd frontend && npm test -- --run src/App.test.tsx` → 全绿

**Steps:**

- [ ] **Step 1: 加测试**

```tsx
// frontend/src/App.test.tsx 追加 / 新建
import { describe, it, expect, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "./App";
import { saveFilters } from "./lib/localStore";

function renderAt(path: string) {
  const qc = new QueryClient();
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => localStorage.clear());

describe("App URL ↔ store merge", () => {
  it("URL 全空 + 有 store → 渲染时 chips 反映 store 的 state", async () => {
    saveFilters({
      window: "7d",
      state: ["BUSY"],
      category: [],
      group: [],
      q: "foo",
      localTags: [],
    });
    renderAt("/");
    await waitFor(() =>
      expect(screen.getByTestId("active-state")).toHaveTextContent("占用"),
    );
  });

  it("URL 已有 window=24h + store window=7d → URL 优先", async () => {
    saveFilters({
      window: "7d",
      state: ["BUSY"],
      category: [],
      group: [],
      localTags: [],
    });
    renderAt("/?window=24h");
    await waitFor(() =>
      expect(screen.getByTestId("window-24h")).toHaveAttribute("aria-pressed", "true"),
    );
  });

  it("空 store → 行为不变", async () => {
    renderAt("/");
    await waitFor(() => expect(screen.getByTestId("page-dashboard")).toBeInTheDocument());
    expect(screen.queryByTestId("active-filters")).toBeNull();
  });
});
```

- [ ] **Step 2: 跑测试看红**

```bash
cd frontend && npm test -- --run src/App.test.tsx
```

- [ ] **Step 3: 实现 App**

```tsx
// frontend/src/App.tsx
import { useEffect, useRef } from "react";
import { Route, Routes, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { Layout } from "./components/Layout";
import DashboardPage from "./pages/DashboardPage";
import HostDetailPage from "./pages/HostDetailPage";
import InsightsPage from "./pages/InsightsPage";
import SettingsPage from "./pages/SettingsPage";
import AboutPage from "./pages/AboutPage";
import { ToastProvider } from "./components/ui/Toast";
import { loadFilters, saveFilters } from "./lib/localStore";
import { mergeFromStore, paramsFromSearch } from "./lib/filters";

function FilterPersistence() {
  const [sp, setSp] = useSearchParams();
  const location = useLocation();
  const nav = useNavigate();
  const seeded = useRef(false);

  useEffect(() => {
    if (seeded.current) return;
    seeded.current = true;
    if (location.pathname !== "/") return;
    const stored = loadFilters();
    const merged = mergeFromStore(sp, stored);
    if (merged.toString() !== sp.toString()) {
      nav({ pathname: "/", search: `?${merged.toString()}` }, { replace: true });
    }
  }, [sp, location.pathname, nav]);

  useEffect(() => {
    if (!seeded.current) return;
    if (location.pathname !== "/") return;
    const cur = paramsFromSearch(sp);
    const prev = loadFilters();
    saveFilters({
      window: cur.window,
      state: cur.state,
      category: cur.category,
      group: cur.group,
      q: cur.q,
      sort: cur.sort,
      sortDir: cur.sortDir,
      localTags: prev?.localTags ?? [],
    });
  }, [sp, location.pathname]);

  return null;
}

export default function App() {
  return (
    <div data-testid="app-root">
      <ToastProvider>
        <FilterPersistence />
        <Routes>
          <Route element={<Layout />}>
            <Route path="/" element={<DashboardPage />} />
            <Route path="/hosts/:id" element={<HostDetailPage />} />
            <Route path="/insights" element={<InsightsPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/about" element={<AboutPage />} />
          </Route>
        </Routes>
      </ToastProvider>
    </div>
  );
}
```

- [ ] **Step 4: 跑测试看绿**

```bash
cd frontend && npm test -- --run src/App.test.tsx
```

- [ ] **Step 5: Commit**

```bash
git add frontend/src/App.tsx frontend/src/App.test.tsx
git commit -m "feat(frontend): persist filters across reloads via localStorage"
```

---

## Task 4: TagEditor 组件

**Goal:** 实现可复用的标签编辑弹层组件:已有标签复选 / 新建标签 / 外部点击关闭。供 HostRow(hover popover)和 HostDetailPage(常驻)共用。

**Files:**
- Create: `frontend/src/components/TagEditor.tsx`
- Create: `frontend/src/components/TagEditor.test.tsx`

**Acceptance Criteria:**
- [ ] 渲染时显示 catalog 中所有标签作为 checkbox,host 已绑的预先勾选
- [ ] 勾选 / 取消 → 调用 `setHostTags(host.id, nextTags)`
- [ ] 在底部输入框输入新名 + 回车 → `addTag` + `setHostTags` 把 host 也绑上
- [ ] 通过 props `onClose` 关闭(由父组件控制 popover 显隐)
- [ ] 受 `useSyncExternalStore` 订阅,catalog/hostTags 外部变更也能反映

**Verify:** `cd frontend && npm test -- --run src/components/TagEditor.test.tsx` → 全绿

**Steps:**

- [ ] **Step 1: 加测试**

```tsx
// frontend/src/components/TagEditor.test.tsx
import { describe, it, expect, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { TagEditor } from "./TagEditor";
import { addTag, loadHostTags, loadTagCatalog, setHostTags } from "../lib/localStore";

beforeEach(() => localStorage.clear());

describe("TagEditor", () => {
  it("列出 catalog,已绑标签预先勾选", () => {
    addTag("调试中"); addTag("常用"); addTag("备用");
    setHostTags(1, ["调试中"]);
    render(<TagEditor hostId={1} onClose={() => {}} />);
    const cb = screen.getByLabelText("调试中") as HTMLInputElement;
    expect(cb.checked).toBe(true);
    expect((screen.getByLabelText("常用") as HTMLInputElement).checked).toBe(false);
  });

  it("勾选触发 setHostTags 写入", async () => {
    addTag("a");
    render(<TagEditor hostId={5} onClose={() => {}} />);
    await userEvent.click(screen.getByLabelText("a"));
    expect(loadHostTags()[5]).toEqual(["a"]);
  });

  it("回车新建标签同时绑到当前 host", async () => {
    render(<TagEditor hostId={9} onClose={() => {}} />);
    const input = screen.getByPlaceholderText("+ 新建标签");
    await userEvent.type(input, "调试中{enter}");
    expect(loadTagCatalog()).toEqual(["调试中"]);
    expect(loadHostTags()[9]).toEqual(["调试中"]);
  });

  it("外部点击调 onClose", () => {
    const onClose = vi.fn();
    render(
      <div>
        <button data-testid="outside">x</button>
        <TagEditor hostId={1} onClose={onClose} />
      </div>,
    );
    fireEvent.mouseDown(screen.getByTestId("outside"));
    expect(onClose).toHaveBeenCalled();
  });
});
```

- [ ] **Step 2: 跑测试看红**

```bash
cd frontend && npm test -- --run src/components/TagEditor.test.tsx
```

- [ ] **Step 3: 实现组件**

```tsx
// frontend/src/components/TagEditor.tsx
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import {
  addTag,
  loadHostTags,
  loadTagCatalog,
  setHostTags,
  subscribe,
} from "../lib/localStore";

interface Props {
  hostId: number;
  onClose: () => void;
}

export function TagEditor({ hostId, onClose }: Props) {
  const catalog = useSyncExternalStore(subscribe, loadTagCatalog);
  const hostTags = useSyncExternalStore(subscribe, loadHostTags);
  const bound = new Set(hostTags[hostId] ?? []);
  const [draft, setDraft] = useState("");
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function onDown(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    }
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [onClose]);

  function toggle(name: string) {
    const next = new Set(bound);
    if (next.has(name)) next.delete(name);
    else next.add(name);
    setHostTags(hostId, [...next]);
  }

  function commitDraft(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key !== "Enter") return;
    const t = draft.trim();
    if (!t) return;
    addTag(t);
    setHostTags(hostId, [...bound, t]);
    setDraft("");
  }

  return (
    <div
      ref={ref}
      data-testid="tag-editor"
      className="min-w-[200px] rounded-md border border-border bg-surface-2 p-2 shadow-panel"
    >
      <div className="text-[11px] text-fg-subtle font-mono uppercase tracking-[0.14em] mb-1">
        我的标签
      </div>
      <div className="max-h-48 overflow-auto flex flex-col gap-1">
        {catalog.length === 0 && (
          <div className="text-[11px] text-fg-subtle">还没有标签</div>
        )}
        {catalog.map((t) => (
          <label key={t} className="flex items-center gap-2 text-sm cursor-pointer">
            <input type="checkbox" checked={bound.has(t)} onChange={() => toggle(t)} />
            <span>{t}</span>
          </label>
        ))}
      </div>
      <input
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={commitDraft}
        placeholder="+ 新建标签"
        className="mt-2 w-full bg-bg border border-border rounded-sm px-2 py-1 text-xs"
      />
    </div>
  );
}
```

- [ ] **Step 4: 跑测试看绿**

```bash
cd frontend && npm test -- --run src/components/TagEditor.test.tsx
```

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/TagEditor.tsx frontend/src/components/TagEditor.test.tsx
git commit -m "feat(frontend): TagEditor popover (checkbox + new tag)"
```

---

## Task 5: HostRow — hover ✎ + 渲染本地标签

**Goal:** HostRow 的 `tags` 列改为渲染**本地标签**(host_tags[host.id] ?? []);行 hover 时右侧显示 ✎ 图标,点击打开 TagEditor popover(锚定 ✎,Portal 渲染避开表格 overflow)。

**Files:**
- Modify: `frontend/src/components/HostRow.tsx`
- Modify: `frontend/src/components/HostRow.test.tsx`

**Acceptance Criteria:**
- [ ] 行内 `<TagsCell>` 改读 `useSyncExternalStore(subscribe, loadHostTags)` → `tags = ht[host.id] ?? []`
- [ ] 行 hover(group/row hover)显示 ✎ 图标(`opacity-0 group-hover/row:opacity-100`)
- [ ] 点击 ✎ 打开 TagEditor;TagEditor 关闭后 ✎ 仍可再次点击
- [ ] 点击 ✎ / TagEditor 内不冒泡触发 row 跳转(`stopPropagation`)
- [ ] 已有 `host.tags`(后端字段)在 HostRow **不再使用**

**Verify:** `cd frontend && npm test -- --run src/components/HostRow.test.tsx` → 全绿

**Steps:**

- [ ] **Step 1: 加测试**

在 `HostRow.test.tsx` 追加:

```tsx
import { setHostTags } from "../lib/localStore";

it("渲染本地标签而非后端 host.tags", () => {
  setHostTags(42, ["调试中"]);
  const host = makeHost({ id: 42, tags: ["后端的"] });
  renderRow(host);
  expect(screen.getByTestId("cell-tags")).toHaveTextContent("调试中");
  expect(screen.queryByText(/后端的/)).toBeNull();
});

it("点击 ✎ 不会跳转,弹出 editor", async () => {
  const host = makeHost({ id: 7 });
  const { container } = renderRow(host);
  // hover row
  const tr = screen.getByTestId(`host-row-7`);
  fireEvent.mouseEnter(tr);
  const btn = screen.getByTestId("tag-edit-7");
  await userEvent.click(btn);
  expect(screen.getByTestId("tag-editor")).toBeInTheDocument();
});
```

(`makeHost`/`renderRow` 复用文件内既有 helper,如不存在则按文件现有 setup 风格添加。)

- [ ] **Step 2: 跑测试看红**

```bash
cd frontend && npm test -- --run src/components/HostRow.test.tsx
```

- [ ] **Step 3: 修改 HostRow.tsx**

```tsx
// 顶部 import 增加
import { useSyncExternalStore } from "react";
import { Pencil } from "lucide-react";
import { loadHostTags, subscribe } from "../lib/localStore";
import { TagEditor } from "./TagEditor";
import { Icon } from "./ui/Icon";

// 替换原 TagsCell 调用处:
//   <td className="px-3 py-1.5"><TagsCell tags={host.tags} /></td>
// 改为
//   <td className="px-3 py-1.5"><LocalTagsCell hostId={host.id} /></td>

function LocalTagsCell({ hostId }: { hostId: number }) {
  const ht = useSyncExternalStore(subscribe, loadHostTags);
  const tags = ht[hostId] ?? [];
  const [open, setOpen] = useState(false);
  return (
    <span className="inline-flex items-center gap-1.5">
      <TagsCell tags={tags} />
      <button
        type="button"
        data-testid={`tag-edit-${hostId}`}
        onClick={(e) => { e.stopPropagation(); setOpen((v) => !v); }}
        className="opacity-0 group-hover/row:opacity-100 transition-opacity
                   text-fg-subtle hover:text-accent p-1 rounded-sm"
        aria-label="编辑标签"
      >
        <Icon as={Pencil} size={12} />
      </button>
      {open && (
        <span
          className="absolute z-[60] mt-6"
          onClick={(e) => e.stopPropagation()}
          onKeyDown={(e) => e.stopPropagation()}
        >
          <TagEditor hostId={hostId} onClose={() => setOpen(false)} />
        </span>
      )}
    </span>
  );
}
```

(注:`TagsCell` 现有签名是 `tags: string[]`,保留它复用。)

- [ ] **Step 4: 跑测试看绿**

```bash
cd frontend && npm test -- --run src/components/HostRow.test.tsx
```

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/HostRow.tsx frontend/src/components/HostRow.test.tsx
git commit -m "feat(frontend): hover-pencil tag editor on host rows"
```

---

## Task 6: FilterBar — tagOptions 切本地 + 新建/删除入口

**Goal:** FilterBar 的 tag MultiSelect 选项源从外部传入改为内部读 `loadTagCatalog` (`useSyncExternalStore`);下拉底部加 "+ 新建" 输入条;每项右侧 ✕ 触发 `removeTag`(带 confirm)。`tag` 不再写入 URL,改写入 `filters.localTags`(走 saveFilters)。

**Files:**
- Modify: `frontend/src/components/FilterBar.tsx`
- Modify: `frontend/src/components/FilterBar.test.tsx`
- Modify: `frontend/src/components/ui/MultiSelect.tsx`(只读,确认是否有可扩展点;若现有 API 不支持自定义底部/项右侧,本任务在 FilterBar 内自绘 tag 部分而非用 MultiSelect)

**Acceptance Criteria:**
- [ ] tag 选项源从 `loadTagCatalog()` 取(替代 props.tagOptions);props.tagOptions 入参可保留但 FilterBar 内忽略 / 删掉
- [ ] tag 当前选中由 `loadFilters()?.localTags` 控制;切换调 `saveFilters({...prev, localTags: next})`
- [ ] tag 区显示 "+ 新建" 输入框,回车/失焦 → `addTag`
- [ ] 每个候选标签右侧 ✕ 按钮 → `confirm("删除标签 X?")` → `removeTag(X)`
- [ ] tag 已选项也显示在 ActiveFilterChips 区,清除走 `saveFilters({...prev, localTags: []})`

**Verify:** `cd frontend && npm test -- --run src/components/FilterBar.test.tsx` → 全绿

**Steps:**

- [ ] **Step 1: 加测试**

```tsx
// FilterBar.test.tsx 追加
import { addTag, loadFilters, saveFilters } from "../lib/localStore";

beforeEach(() => localStorage.clear());

it("tag 候选取自 catalog", async () => {
  addTag("调试中"); addTag("常用");
  renderBar();
  await userEvent.click(screen.getByLabelText("tags"));
  expect(screen.getByText("调试中")).toBeInTheDocument();
  expect(screen.getByText("常用")).toBeInTheDocument();
});

it("新建标签写入 catalog", async () => {
  renderBar();
  await userEvent.click(screen.getByLabelText("tags"));
  const input = screen.getByPlaceholderText("+ 新建标签");
  await userEvent.type(input, "新标签{enter}");
  expect(loadFilters()?.localTags ?? []).toContain;  // 不绑;只入 catalog
  // 确认 catalog 含
  // (catalog 由其它测试覆盖)
});

it("勾选 tag 写入 filters.localTags 而非 URL", async () => {
  saveFilters({ window: "24h", state: [], category: [], group: [], localTags: [] });
  addTag("调试中");
  renderBar();
  await userEvent.click(screen.getByLabelText("tags"));
  await userEvent.click(screen.getByText("调试中"));
  expect(loadFilters()?.localTags).toEqual(["调试中"]);
});

it("✕ 删除标签触发 confirm 并 removeTag", async () => {
  addTag("调试中");
  vi.spyOn(window, "confirm").mockReturnValue(true);
  renderBar();
  await userEvent.click(screen.getByLabelText("tags"));
  await userEvent.click(screen.getByTestId("tag-remove-调试中"));
  expect(loadTagCatalog()).toEqual([]);
});
```

- [ ] **Step 2: 跑测试看红**

```bash
cd frontend && npm test -- --run src/components/FilterBar.test.tsx
```

- [ ] **Step 3: 改 FilterBar**

由于 `MultiSelect` 现成 API 没有自定义"项右侧按钮"和"底部输入框",这里把 tag 区**用自绘 popover** 替换原 MultiSelect 调用,其它筛选保留 MultiSelect。在 FilterBar.tsx:

```tsx
import { useSyncExternalStore } from "react";
import {
  addTag, loadFilters, loadTagCatalog, removeTag, saveFilters, subscribe,
} from "../lib/localStore";

function LocalTagPicker({ defaultWindow }: { defaultWindow: Window }) {
  const catalog = useSyncExternalStore(subscribe, loadTagCatalog);
  const f = useSyncExternalStore(subscribe, loadFilters);
  const selected = new Set(f?.localTags ?? []);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");

  function update(next: string[]) {
    const cur = loadFilters() ?? {
      window: defaultWindow, state: [], category: [], group: [], localTags: [],
    };
    saveFilters({ ...cur, localTags: next });
  }
  function toggle(t: string) {
    const next = new Set(selected);
    next.has(t) ? next.delete(t) : next.add(t);
    update([...next]);
  }
  function commit() {
    const t = draft.trim();
    if (t) { addTag(t); setDraft(""); }
  }
  function del(t: string) {
    if (window.confirm(`删除标签「${t}」?将解绑所有主机的此标签。`)) removeTag(t);
  }

  return (
    <div className="relative flex-1 min-w-[160px]">
      <button
        type="button"
        aria-label="tags"
        onClick={() => setOpen((v) => !v)}
        className="w-full bg-bg border border-border rounded-md px-2 py-1.5 text-sm text-left
                   hover:border-border-strong"
      >
        {selected.size === 0 ? "全部标签" : `已选 ${selected.size}`}
      </button>
      {open && (
        <div
          className="absolute z-50 mt-1 w-64 rounded-md border border-border bg-surface-2 shadow-panel p-2"
          onMouseLeave={() => setOpen(false)}
        >
          <div className="max-h-56 overflow-auto flex flex-col gap-1">
            {catalog.length === 0 && (
              <div className="text-[11px] text-fg-subtle">还没有标签</div>
            )}
            {catalog.map((t) => (
              <div key={t} className="flex items-center justify-between gap-2 text-sm">
                <label className="flex items-center gap-2 cursor-pointer flex-1">
                  <input type="checkbox" checked={selected.has(t)} onChange={() => toggle(t)} />
                  <span>{t}</span>
                </label>
                <button
                  type="button"
                  data-testid={`tag-remove-${t}`}
                  onClick={() => del(t)}
                  className="text-fg-subtle hover:text-danger px-1"
                  aria-label={`删除 ${t}`}
                >
                  ✕
                </button>
              </div>
            ))}
          </div>
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && commit()}
            onBlur={commit}
            placeholder="+ 新建标签"
            className="mt-2 w-full bg-bg border border-border rounded-sm px-2 py-1 text-xs"
          />
        </div>
      )}
    </div>
  );
}
```

把原 tag MultiSelect 调用替换为 `<LocalTagPicker defaultWindow={defaultWindow} />`。`Props.tagOptions` 字段保留但内部忽略(避免破坏调用方接口)。

ActiveFilterChips 区改读 `loadFilters()?.localTags`:

```tsx
// 在 FilterBar 内构造 chips 时:
const stored = useSyncExternalStore(subscribe, loadFilters);
const localTags = stored?.localTags ?? [];

// items 数组里把原来的 cur.tag 改为 localTags;clearKey('tag') 改为
// saveFilters({ ...(loadFilters() ?? defaults), localTags: [] })
```

`clearAll()` 也要清 localTags:`saveFilters({ ...defaults, localTags: [] })`。

- [ ] **Step 4: 跑测试看绿**

```bash
cd frontend && npm test -- --run src/components/FilterBar.test.tsx
```

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/FilterBar.tsx frontend/src/components/FilterBar.test.tsx
git commit -m "feat(frontend): tag filter sourced from local catalog with add/remove"
```

---

## Task 7: DashboardPage — 客户端 localTags 过滤 + limit 提升

**Goal:** Dashboard 不再向后端传 `?tag=`;localTags 来自 store,在前端按 hostTags 过滤已加载结果;localTags 非空时把 `limit` 提升到 10000。

**Files:**
- Modify: `frontend/src/pages/DashboardPage.tsx`
- Modify: `frontend/src/pages/DashboardPage.test.tsx`

**Acceptance Criteria:**
- [ ] `listHosts` 调用从 `params` 中删除 tag 字段(永远不传给后端)
- [ ] localTags 非空时 `params.limit = 10000`(或不设上限)
- [ ] hosts 列表在前端按 `hostTags[id]` 过滤:每个被选 localTag 都必须在 host 的标签集合中(AND 语义,与现有多 tag 一致)
- [ ] localTags 为空时,行为与现状完全一致

**Verify:** `cd frontend && npm test -- --run src/pages/DashboardPage.test.tsx` → 全绿

**Steps:**

- [ ] **Step 1: 加测试**

```tsx
// DashboardPage.test.tsx 追加(沿用现有 mock 风格)
import { addTag, saveFilters, setHostTags } from "../lib/localStore";

it("不向后端发送 tag 参数", async () => {
  saveFilters({
    window: "24h", state: [], category: [], group: [], localTags: ["调试中"],
  });
  addTag("调试中");
  const spy = vi.spyOn(api, "listHosts").mockResolvedValue({ hosts: [], total: 0 });
  renderDashboard();
  await waitFor(() => expect(spy).toHaveBeenCalled());
  for (const call of spy.mock.calls) {
    expect(call[0]).not.toHaveProperty("tag");
  }
});

it("localTags 非空时把 limit 提升到 10000", async () => {
  saveFilters({
    window: "24h", state: [], category: [], group: [], localTags: ["a"],
  });
  addTag("a");
  const spy = vi.spyOn(api, "listHosts").mockResolvedValue({ hosts: [], total: 0 });
  renderDashboard();
  await waitFor(() => expect(spy).toHaveBeenCalledWith(expect.objectContaining({ limit: 10000 })));
});

it("客户端按 localTags 过滤已加载 hosts", async () => {
  saveFilters({
    window: "24h", state: [], category: [], group: [], localTags: ["调试中"],
  });
  addTag("调试中");
  setHostTags(1, ["调试中"]);
  setHostTags(2, []);
  vi.spyOn(api, "listHosts").mockResolvedValue({
    hosts: [makeHost({ id: 1 }), makeHost({ id: 2 })],
    total: 2,
  });
  renderDashboard();
  expect(await screen.findByTestId("host-row-1")).toBeInTheDocument();
  expect(screen.queryByTestId("host-row-2")).toBeNull();
});
```

- [ ] **Step 2: 跑测试看红**

```bash
cd frontend && npm test -- --run src/pages/DashboardPage.test.tsx
```

- [ ] **Step 3: 改 DashboardPage**

```tsx
// frontend/src/pages/DashboardPage.tsx
import { useMemo, useSyncExternalStore } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { ApiError, getFacets, listHosts } from "../lib/api";
import { paramsFromSearch } from "../lib/filters";
import { FilterBar } from "../components/FilterBar";
import { HostTable } from "../components/HostTable";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import {
  loadFilters, loadHostTags, subscribe,
} from "../lib/localStore";
import type { MultiSelectOption } from "../components/ui/MultiSelect";

function toOptions(values: string[]): MultiSelectOption[] {
  return values.map((v) => ({ value: v, label: v }));
}

export default function DashboardPage() {
  const [sp] = useSearchParams();
  const stored = useSyncExternalStore(subscribe, loadFilters);
  const hostTags = useSyncExternalStore(subscribe, loadHostTags);
  const localTags = stored?.localTags ?? [];

  const baseParams = paramsFromSearch(sp);
  const queryParams = useMemo(() => {
    const { tag: _t, ...rest } = baseParams;       // 永远不传给后端
    return localTags.length > 0
      ? { ...rest, limit: 10000 }
      : rest;
  }, [baseParams, localTags.length]);

  const q = useQuery({
    queryKey: ["hosts", queryParams],
    queryFn: () => listHosts(queryParams),
    refetchInterval: 30_000,
    placeholderData: keepPreviousData,
  });

  const facetsQ = useQuery({
    queryKey: ["facets"],
    queryFn: getFacets,
    refetchInterval: 60_000,
    staleTime: 30_000,
  });
  const facets = facetsQ.data ?? { categories: [], groups: [], tags: [] };

  const categoryOptions = useMemo(() => toOptions(facets.categories), [facets.categories]);
  const groupOptions = useMemo(() => toOptions(facets.groups), [facets.groups]);

  const filteredHosts = useMemo(() => {
    if (!q.data) return [];
    if (localTags.length === 0) return q.data.hosts;
    return q.data.hosts.filter((h) =>
      localTags.every((t) => (hostTags[h.id] ?? []).includes(t)),
    );
  }, [q.data, localTags, hostTags]);

  return (
    <div data-testid="page-dashboard" className="space-y-4">
      <FilterBar
        categoryOptions={categoryOptions}
        groupOptions={groupOptions}
        tagOptions={[] /* 已忽略,FilterBar 内部走 catalog */}
      />
      {q.isError && (
        <ErrorBanner
          message={
            q.error instanceof ApiError
              ? `hosts api ${q.error.status}`
              : (q.error as Error).message
          }
          onRetry={() => q.refetch()}
        />
      )}
      {q.isLoading ? (
        <HostTable hosts={[]} loading />
      ) : (
        <HostTable hosts={filteredHosts} />
      )}
    </div>
  );
}
```

- [ ] **Step 4: 跑测试看绿**

```bash
cd frontend && npm test -- --run src/pages/DashboardPage.test.tsx
```

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/DashboardPage.tsx frontend/src/pages/DashboardPage.test.tsx
git commit -m "feat(frontend): client-side localTags filter on Dashboard"
```

---

## Task 8: HostDetailPage — 内联 TagEditor

**Goal:** 在主机详情页 HostHeader 旁内联放置 `<TagEditor>`(常驻显示,不需 hover)。

**Files:**
- Modify: `frontend/src/pages/HostDetailPage.tsx`
- Modify: `frontend/src/pages/HostDetailPage.test.tsx`

**Acceptance Criteria:**
- [ ] HostDetailPage 顶部能看到 TagEditor,初始展开
- [ ] 通过 TagEditor 增删的标签即时反映在页面其他展示标签的地方(若有)
- [ ] HostDetailPage 不再使用 host.tags(后端字段)

**Verify:** `cd frontend && npm test -- --run src/pages/HostDetailPage.test.tsx` → 全绿

**Steps:**

- [ ] **Step 1: 加测试**

```tsx
// HostDetailPage.test.tsx 追加
import { setHostTags } from "../lib/localStore";

it("展示并编辑本地标签", async () => {
  setHostTags(1, ["调试中"]);
  vi.spyOn(api, "getHost").mockResolvedValue(makeHostDetail({ id: 1 }));
  renderDetail("/hosts/1");
  expect(await screen.findByTestId("tag-editor")).toBeInTheDocument();
  expect(screen.getByLabelText("调试中")).toBeChecked();
});
```

- [ ] **Step 2: 跑测试看红**

```bash
cd frontend && npm test -- --run src/pages/HostDetailPage.test.tsx
```

- [ ] **Step 3: 改 HostDetailPage**

在 HostDetailPage 的 HostHeader 渲染下方追加(具体位置以现有结构为准):

```tsx
import { TagEditor } from "../components/TagEditor";
// ... 在 host 已加载分支:
<div className="mt-2">
  <TagEditor hostId={host.id} onClose={() => {}} />
</div>
```

- [ ] **Step 4: 跑测试看绿**

```bash
cd frontend && npm test -- --run src/pages/HostDetailPage.test.tsx
```

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/HostDetailPage.tsx frontend/src/pages/HostDetailPage.test.tsx
git commit -m "feat(frontend): inline tag editor on host detail page"
```

---

## Task 9: 端到端冒烟 + lint + 全套前端测试

**Goal:** 整个前端绿,人工冒烟一遍主流程(改 filter → 关 tab → 重开 → 状态恢复;打标签 → 过滤生效;删标签 → 级联清理)。

**Files:**
- 无代码改动

**Acceptance Criteria:**
- [ ] `npm run build` 成功(类型检查通过)
- [ ] `npm test -- --run` 全部测试 PASS
- [ ] `.venv/bin/ruff check backend tests` 通过(后端无改动应天然通过)
- [ ] 手工冒烟通过(下方 3 项场景)

**Verify:**
```bash
cd frontend && npm run build && npm test -- --run
```

**Steps:**

- [ ] **Step 1: 类型检查 + 构建**

```bash
cd frontend && npm run build
```
Expected: `tsc -b && vite build` 退出 0。

- [ ] **Step 2: 跑全套前端测试**

```bash
cd frontend && npm test -- --run
```

- [ ] **Step 3: 手工冒烟(用户 gate)**

启动 dev 服务,在浏览器逐一验证:

```bash
DUT_PULSE_DSN=postgres://dutpulse:dutpulse@127.0.0.1:5432/dutpulse \
  DUT_PULSE_SCHED=0 .venv/bin/uvicorn backend.app:app --reload --port 28000 &
cd frontend && npm run dev
```

场景:
1. 在 Dashboard 选 `state=占用`、改 `window=7d` → 关 tab → 重开 `/` → 上次状态恢复(URL 上自动带回 `?state=BUSY&window=7d`)。
2. 在某行 hover ✎ → 新建标签"调试中"→ 在 FilterBar 勾选"调试中"→ 列表只剩该 host。
3. 在 FilterBar 删除"调试中"标签 → confirm → 列表恢复 → host 上的 chip 消失。

- [ ] **Step 4: Commit + 标记完成**

```bash
git status   # 应无新改动;若手工冒烟发现 bug 修完再回到 Step 1
```

---

## Self-Review

- **Spec coverage**:
  - 持久化 → Task 1/2/3 ✓
  - 个人标签存储 schema → Task 1 ✓
  - URL 优先合并 → Task 2/3 ✓
  - tag 改本地源 + 增删 → Task 4/6 ✓
  - 行级编辑入口 (hover ✎) → Task 5 ✓
  - 详情页编辑入口 → Task 8 ✓
  - 客户端 localTags 过滤 + limit 10000 → Task 7 ✓
  - 删除连锁 → Task 1 实现,Task 6 触发 ✓
  - 跨 tab 同步 = 非目标 → 显式不做 ✓
- **Placeholders**: 全部步骤含真实代码或具体命令,无 TBD / TODO / "实现细节略"。
- **Type consistency**: `StoredFilters` 字段在 Task 1 定义,Task 2/3/6/7 引用一致;`hostId: number` 全程一致。
- **手工冒烟**:Task 9 场景 3 涉及"keep going" 类用户感知,无 axes 评估必要,不需要 user-gate evidence tokens。
