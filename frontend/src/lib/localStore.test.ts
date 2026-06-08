import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import {
  addTag,
  K_CATALOG,
  K_FILTERS,
  K_HOST_TAGS,
  getFiltersSnapshot,
  getHostTagsSnapshot,
  getTagCatalogSnapshot,
  loadFilters,
  loadHostTags,
  loadTagCatalog,
  removeTag,
  saveFilters,
  setHostTags,
  subscribe,
} from "./localStore";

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
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("localStore", () => {
  test("round-trips filters", () => {
    const filters = {
      window: "7d" as const,
      state: ["BUSY" as const],
      category: [],
      group: [],
      q: "foo",
      localTags: ["a"],
    };

    saveFilters(filters);

    expect(loadFilters()).toEqual(filters);
  });

  test("sets and gets host tags", () => {
    setHostTags(7, ["调试中", "常用"]);

    expect(loadHostTags()[7]).toEqual(["调试中", "常用"]);
  });

  test("drops a host tag entry when setting an empty array", () => {
    setHostTags(7, ["常用"]);
    setHostTags(7, []);

    expect(loadHostTags()).not.toHaveProperty("7");
  });

  test("adds tags once and keeps the catalog sorted", () => {
    addTag("zeta");
    addTag("alpha");
    addTag("zeta");

    expect(loadTagCatalog()).toEqual(["alpha", "zeta"]);
  });

  test("ignores duplicate tag adds without writing", () => {
    let count = 0;
    const unsubscribe = subscribe(() => {
      count += 1;
    });

    addTag("a");
    addTag("a");

    unsubscribe();
    expect(count).toBe(1);
  });

  test("removes tags from catalog, host tags, and filter local tags", () => {
    window.localStorage.setItem(K_CATALOG, JSON.stringify(["keep", "drop"]));
    window.localStorage.setItem(
      K_HOST_TAGS,
      JSON.stringify({ 7: ["keep", "drop"], 8: ["drop"] }),
    );
    saveFilters({
      window: "24h",
      state: [],
      category: [],
      group: [],
      localTags: ["keep", "drop"],
    });

    removeTag("drop");

    expect(loadTagCatalog()).toEqual(["keep"]);
    expect(loadHostTags()).toEqual({ 7: ["keep"] });
    expect(loadFilters()?.localTags).toEqual(["keep"]);
  });

  test("removing a tag emits one event for a cascade mutation", () => {
    window.localStorage.setItem(K_CATALOG, JSON.stringify(["keep", "drop"]));
    window.localStorage.setItem(
      K_HOST_TAGS,
      JSON.stringify({ 7: ["keep", "drop"], 8: ["drop"] }),
    );
    saveFilters({
      window: "24h",
      state: [],
      category: [],
      group: [],
      localTags: ["keep", "drop"],
    });

    let count = 0;
    const unsubscribe = subscribe(() => {
      count += 1;
    });

    removeTag("drop");

    unsubscribe();
    expect(count).toBe(1);
  });

  test("removing an absent tag does not write or notify", () => {
    window.localStorage.setItem(K_CATALOG, JSON.stringify(["keep"]));
    window.localStorage.setItem(K_HOST_TAGS, JSON.stringify({ 7: ["keep"] }));
    saveFilters({
      window: "24h",
      state: [],
      category: [],
      group: [],
      localTags: ["keep"],
    });

    let count = 0;
    const unsubscribe = subscribe(() => {
      count += 1;
    });

    removeTag("absent");

    unsubscribe();
    expect(count).toBe(0);
    expect(loadTagCatalog()).toEqual(["keep"]);
    expect(loadHostTags()).toEqual({ 7: ["keep"] });
    expect(loadFilters()?.localTags).toEqual(["keep"]);
  });

  test("returns null for malformed filters JSON without throwing", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    window.localStorage.setItem(K_FILTERS, "{bad json");

    expect(() => loadFilters()).not.toThrow();
    expect(loadFilters()).toBeNull();
    expect(warn).toHaveBeenCalled();
  });

  test("warns and does not throw when storage writes fail", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    vi.spyOn(window.localStorage, "setItem").mockImplementation(() => {
      throw new DOMException("quota exceeded", "QuotaExceededError");
    });

    expect(() =>
      saveFilters({
        window: "7d",
        state: [],
        category: [],
        group: [],
        localTags: [],
      }),
    ).not.toThrow();
    expect(warn).toHaveBeenCalled();
  });

  test("returns fallbacks when the localStorage getter throws", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    Object.defineProperty(window, "localStorage", {
      configurable: true,
      get() {
        throw new DOMException("blocked", "SecurityError");
      },
    });

    expect(() => loadFilters()).not.toThrow();
    expect(() => loadHostTags()).not.toThrow();
    expect(() => loadTagCatalog()).not.toThrow();
    expect(loadFilters()).toBeNull();
    expect(loadHostTags()).toEqual({});
    expect(loadTagCatalog()).toEqual([]);
    expect(warn).toHaveBeenCalled();
  });

  test("warns without throwing or notifying when the localStorage getter throws on write", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    let count = 0;
    const unsubscribe = subscribe(() => {
      count += 1;
    });
    Object.defineProperty(window, "localStorage", {
      configurable: true,
      get() {
        throw new DOMException("blocked", "SecurityError");
      },
    });

    expect(() =>
      saveFilters({
        window: "7d",
        state: [],
        category: [],
        group: [],
        localTags: [],
      }),
    ).not.toThrow();

    unsubscribe();
    expect(count).toBe(0);
    expect(warn).toHaveBeenCalled();
  });

  test("snapshot fallbacks stay stable when the localStorage getter throws", () => {
    vi.spyOn(console, "warn").mockImplementation(() => undefined);
    Object.defineProperty(window, "localStorage", {
      configurable: true,
      get() {
        throw new DOMException("blocked", "SecurityError");
      },
    });

    expect(getFiltersSnapshot()).toBe(getFiltersSnapshot());
    expect(getHostTagsSnapshot()).toBe(getHostTagsSnapshot());
    expect(getTagCatalogSnapshot()).toBe(getTagCatalogSnapshot());
  });

  test("notifies subscribers for writes", () => {
    let count = 0;
    const unsubscribe = subscribe(() => {
      count += 1;
    });

    addTag("a");
    setHostTags(7, ["a"]);
    saveFilters({
      window: "7d",
      state: ["BUSY"],
      category: [],
      group: [],
      q: "foo",
      localTags: ["a"],
    });

    unsubscribe();
    expect(count).toBe(3);
  });

  test("subscribers see the latest host tags snapshot during notification", () => {
    let snapshot = getHostTagsSnapshot();
    const unsubscribe = subscribe(() => {
      snapshot = getHostTagsSnapshot();
    });

    setHostTags(7, ["a"]);

    unsubscribe();
    expect(snapshot[7]).toEqual(["a"]);
  });

  test("exposes snapshot functions matching load functions", () => {
    saveFilters({
      window: "7d",
      state: ["BUSY"],
      category: [],
      group: [],
      q: "foo",
      localTags: ["a"],
    });
    setHostTags(7, ["a"]);
    addTag("a");

    expect(getFiltersSnapshot()).toEqual(loadFilters());
    expect(getHostTagsSnapshot()).toEqual(loadHostTags());
    expect(getTagCatalogSnapshot()).toEqual(loadTagCatalog());
  });

  test("snapshot functions keep stable references between writes", () => {
    saveFilters({
      window: "7d",
      state: ["BUSY"],
      category: [],
      group: [],
      q: "foo",
      localTags: ["a"],
    });
    setHostTags(7, ["a"]);
    addTag("a");

    expect(getFiltersSnapshot()).toBe(getFiltersSnapshot());
    expect(getHostTagsSnapshot()).toBe(getHostTagsSnapshot());
    expect(getTagCatalogSnapshot()).toBe(getTagCatalogSnapshot());
  });

  test("snapshot references change after relevant writes", () => {
    saveFilters({
      window: "7d",
      state: ["BUSY"],
      category: [],
      group: [],
      q: "foo",
      localTags: ["a"],
    });
    setHostTags(7, ["a"]);
    addTag("a");

    const filters = getFiltersSnapshot();
    const hostTags = getHostTagsSnapshot();
    const catalog = getTagCatalogSnapshot();

    saveFilters({
      window: "30d",
      state: [],
      category: [],
      group: [],
      localTags: [],
    });
    setHostTags(7, ["b"]);
    addTag("b");

    expect(getFiltersSnapshot()).not.toBe(filters);
    expect(getHostTagsSnapshot()).not.toBe(hostTags);
    expect(getTagCatalogSnapshot()).not.toBe(catalog);
  });
});
