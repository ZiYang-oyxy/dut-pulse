import type { ListHostsParams, SortDir, SortKey, State, Window } from "../types";

const VALID_WINDOWS: Window[] = ["24h", "7d", "30d"];
const VALID_STATES: State[] = ["BUSY", "OCCUPIED", "IDLE_R", "FREE", "UNREACH", "AUTHFAIL"];
const VALID_SORTS: SortKey[] = ["hostname", "state", "min_idle_sec", "vacancy_rate"];

function parseSort(raw: string | null): { sort?: SortKey; sortDir?: SortDir } {
  if (!raw) return {};
  const [k, d] = raw.split(":", 2);
  if (!VALID_SORTS.includes(k as SortKey)) return {};
  const dir: SortDir = d === "desc" ? "desc" : "asc";
  return { sort: k as SortKey, sortDir: dir };
}

export function paramsFromSearch(
  sp: URLSearchParams,
  opts: { defaultWindow?: Window } = {},
): Required<
  Pick<ListHostsParams, "window" | "tag" | "category" | "group" | "state">
> &
  ListHostsParams {
  const win = sp.get("window") as Window | null;
  const { sort, sortDir } = parseSort(sp.get("sort"));
  const defaultWindow = opts.defaultWindow ?? "24h";
  return {
    category: sp.getAll("category"),
    group: sp.getAll("group"),
    tag: sp.getAll("tag"),
    state: sp.getAll("state").filter((s): s is State => VALID_STATES.includes(s as State)),
    q: sp.get("q") || undefined,
    window: VALID_WINDOWS.includes(win as Window) ? (win as Window) : defaultWindow,
    sort,
    sortDir,
  };
}

export function searchFromParams(
  p: ListHostsParams,
  opts: { defaultWindow?: Window } = {},
): URLSearchParams {
  const out = new URLSearchParams();
  if (p.category && p.category.length > 0) {
    for (const c of p.category) out.append("category", c);
  }
  if (p.group && p.group.length > 0) {
    for (const g of p.group) out.append("group", g);
  }
  if (p.tag && p.tag.length > 0) {
    for (const t of p.tag) out.append("tag", t);
  }
  if (p.state && p.state.length > 0) {
    for (const s of p.state) out.append("state", s);
  }
  if (p.q) out.set("q", p.q);
  const defaultWindow = opts.defaultWindow ?? "24h";
  if (p.window && p.window !== defaultWindow) out.set("window", p.window);
  if (p.sort) {
    out.set("sort", p.sortDir === "desc" ? `${p.sort}:desc` : p.sort);
  }
  return out;
}

export function hasAnyFilter(p: ListHostsParams): boolean {
  return Boolean(
    p.q ||
      (p.category && p.category.length > 0) ||
      (p.group && p.group.length > 0) ||
      (p.tag && p.tag.length > 0) ||
      (p.state && p.state.length > 0),
  );
}
