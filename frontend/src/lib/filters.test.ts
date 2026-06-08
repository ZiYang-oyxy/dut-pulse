import { describe, expect, it } from "vitest";
import {
  hasAnyFilter,
  hostQueryParamsFromSearch,
  mergeFromStore,
  paramsFromSearch,
  searchFromParams,
} from "./filters";
import type { StoredFilters } from "./localStore";

const baseStored: StoredFilters = {
  window: "7d",
  state: ["BUSY"],
  category: ["GPU"],
  group: [],
  q: "foo",
  localTags: ["调试中"],
};

describe("paramsFromSearch", () => {
  it("parses defaults", () => {
    const p = paramsFromSearch(new URLSearchParams(""));
    expect(p.window).toBe("24h");
    expect(p.category).toEqual([]);
  });

  it("validates window", () => {
    expect(paramsFromSearch(new URLSearchParams("window=lol")).window).toBe("24h");
    expect(paramsFromSearch(new URLSearchParams("window=7d")).window).toBe("7d");
  });

  it("解析多 state 并过滤非法值", () => {
    expect(paramsFromSearch(new URLSearchParams("")).state).toEqual([]);
    expect(paramsFromSearch(new URLSearchParams("state=NOPE")).state).toEqual([]);
    expect(paramsFromSearch(new URLSearchParams("state=BUSY")).state).toEqual(["BUSY"]);
    expect(
      paramsFromSearch(new URLSearchParams("state=BUSY&state=FREE&state=NOPE")).state,
    ).toEqual(["BUSY", "FREE"]);
  });

  it("does not read localTags from URL params", () => {
    const p = paramsFromSearch(new URLSearchParams("localTags=x&tag=backend"));
    expect("localTags" in p).toBe(false);
    expect(p.tag).toEqual(["backend"]);
  });
});

describe("hostQueryParamsFromSearch", () => {
  it("drops URL tag filters for host queries", () => {
    const p = hostQueryParamsFromSearch(new URLSearchParams("tag=backend&category=GPU"));

    expect(p.tag).toEqual([]);
    expect(p.category).toEqual(["GPU"]);
  });
});

describe("mergeFromStore", () => {
  it("uses stored filters when URL has no known filter params", () => {
    const merged = mergeFromStore(new URLSearchParams(), baseStored);

    expect(merged.get("window")).toBe("7d");
    expect(merged.getAll("state")).toEqual(["BUSY"]);
    expect(merged.get("q")).toBe("foo");
    expect(merged.getAll("category")).toEqual(["GPU"]);
    expect(merged.has("localTags")).toBe(false);
    expect(merged.has("tag")).toBe(false);
  });

  it("keeps URL values and fills missing fields from stored filters", () => {
    const merged = mergeFromStore(new URLSearchParams("window=24h"), baseStored);

    expect(merged.get("window")).toBe("24h");
    expect(merged.getAll("state")).toEqual(["BUSY"]);
    expect(merged.get("q")).toBe("foo");
  });

  it("strips localTags when URL already has a known filter param", () => {
    const merged = mergeFromStore(new URLSearchParams("window=24h&localTags=x"), baseStored);

    expect(merged.get("window")).toBe("24h");
    expect(merged.has("localTags")).toBe(false);
  });

  it("returns an equivalent copy when stored filters are null", () => {
    const input = new URLSearchParams("window=7d&state=BUSY");
    const merged = mergeFromStore(input, null);

    expect(merged).not.toBe(input);
    expect(merged.toString()).toBe(input.toString());
  });
});

describe("searchFromParams", () => {
  it("omits 24h default", () => {
    const sp = searchFromParams({ category: ["x"], window: "24h" });
    expect(sp.toString()).toBe("category=x");
  });

  it("includes non-default window", () => {
    const sp = searchFromParams({ window: "7d" });
    expect(sp.toString()).toBe("window=7d");
  });
});

describe("filters · category/group/multi-tag", () => {
  it("paramsFromSearch: 解析多 category/group/tag", () => {
    const sp = new URLSearchParams(
      "category=GPU&category=CPU&group=ai&tag=cuda12&tag=v100",
    );
    const p = paramsFromSearch(sp);
    expect(p.category).toEqual(["GPU", "CPU"]);
    expect(p.group).toEqual(["ai"]);
    expect(p.tag).toEqual(["cuda12", "v100"]);
  });

  it("paramsFromSearch: 空时 category/group/tag 都是 []", () => {
    const p = paramsFromSearch(new URLSearchParams(""));
    expect(p.tag).toEqual([]);
    expect(p.category).toEqual([]);
    expect(p.group).toEqual([]);
  });

  it("searchFromParams: 多 tag 都序列化", () => {
    const out = searchFromParams({ window: "24h", tag: ["a", "b"] });
    expect(out.getAll("tag")).toEqual(["a", "b"]);
  });

  it("searchFromParams: 多 category/group 都序列化", () => {
    const out = searchFromParams({
      window: "24h",
      category: ["X", "Y"],
      group: ["Z"],
    });
    expect(out.getAll("category")).toEqual(["X", "Y"]);
    expect(out.getAll("group")).toEqual(["Z"]);
  });

  it("hasAnyFilter: tag/category/group.length>0 也算", () => {
    expect(hasAnyFilter({ window: "24h", tag: ["a"] })).toBe(true);
    expect(hasAnyFilter({ window: "24h", tag: [] })).toBe(false);
    expect(hasAnyFilter({ window: "24h", category: ["X"], tag: [] })).toBe(true);
    expect(hasAnyFilter({ window: "24h", group: ["Y"], tag: [] })).toBe(true);
  });

  it("searchFromParams: 多 state 都序列化", () => {
    const out = searchFromParams({ window: "24h", state: ["BUSY", "FREE"] });
    expect(out.getAll("state")).toEqual(["BUSY", "FREE"]);
  });

  it("hasAnyFilter: state.length>0 也算", () => {
    expect(hasAnyFilter({ window: "24h", state: ["BUSY"] })).toBe(true);
    expect(hasAnyFilter({ window: "24h", state: [] })).toBe(false);
  });
});

describe("paramsFromSearch · sort", () => {
  it("parses 'min_idle_sec:desc'", () => {
    const r = paramsFromSearch(new URLSearchParams("sort=min_idle_sec:desc"));
    expect(r.sort).toBe("min_idle_sec");
    expect(r.sortDir).toBe("desc");
  });
  it("ignores narrowed-out sort keys (cpu_busy_pct/mem_used_pct/disk_root_pct)", () => {
    expect(paramsFromSearch(new URLSearchParams("sort=cpu_busy_pct:desc")).sort).toBeUndefined();
    expect(paramsFromSearch(new URLSearchParams("sort=mem_used_pct")).sort).toBeUndefined();
    expect(paramsFromSearch(new URLSearchParams("sort=disk_root_pct:asc")).sort).toBeUndefined();
  });
  it("defaults dir to asc", () => {
    const r = paramsFromSearch(new URLSearchParams("sort=hostname"));
    expect(r.sort).toBe("hostname");
    expect(r.sortDir).toBe("asc");
  });
  it("ignores invalid sort key", () => {
    const r = paramsFromSearch(new URLSearchParams("sort=evil"));
    expect(r.sort).toBeUndefined();
  });
  it("accepts vacancy_rate sort key", () => {
    const r = paramsFromSearch(new URLSearchParams("sort=vacancy_rate:desc"));
    expect(r.sort).toBe("vacancy_rate");
    expect(r.sortDir).toBe("desc");
  });
});

describe("searchFromParams · sort", () => {
  it("omits :asc suffix", () => {
    expect(searchFromParams({ sort: "hostname", sortDir: "asc" }).toString())
      .toBe("sort=hostname");
  });
  it("includes :desc suffix", () => {
    expect(searchFromParams({ sort: "min_idle_sec", sortDir: "desc" }).toString())
      .toBe("sort=min_idle_sec%3Adesc");
  });
});
