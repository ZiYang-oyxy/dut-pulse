import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowUp, ArrowDown } from "lucide-react";
import { Icon } from "./ui/Icon";
import type { InsightsRow, InsightsSortKey } from "../types";

interface Props {
  rows: InsightsRow[];
  loading?: boolean;
  initialSort?: { key: InsightsSortKey; dir: "asc" | "desc" };
}

interface ColDef {
  key: InsightsSortKey;
  label: string;
  numeric: boolean;
  fmt?: (r: InsightsRow) => string;
}

function fmtPct(v: number | null): string {
  return v === null ? "—" : `${v.toFixed(1)}%`;
}

const COLS: ColDef[] = [
  { key: "hostname", label: "主机", numeric: false },
  { key: "busy_pct", label: "BUSY", numeric: true, fmt: (r) => fmtPct(r.busy_pct) },
  { key: "occupancy_pct", label: "OCC", numeric: true, fmt: (r) => fmtPct(r.occupancy_pct) },
  { key: "waste_pct", label: "WASTE", numeric: true, fmt: (r) => fmtPct(r.waste_pct) },
  { key: "online_pct", label: "ONLINE", numeric: true, fmt: (r) => fmtPct(r.online_pct) },
  { key: "users_uniq", label: "USERS", numeric: true, fmt: (r) => String(r.users_uniq) },
  { key: "reboots", label: "RB", numeric: true, fmt: (r) => String(r.reboots) },
];

function compare(
  a: InsightsRow,
  b: InsightsRow,
  key: InsightsSortKey,
  dir: "asc" | "desc",
): number {
  const sgn = dir === "asc" ? 1 : -1;
  const va = a[key];
  const vb = b[key];
  // null / undefined → push to end regardless of dir
  if (va === null || va === undefined) {
    if (vb === null || vb === undefined) return 0;
    return 1;
  }
  if (vb === null || vb === undefined) return -1;
  if (typeof va === "number" && typeof vb === "number") return (va - vb) * sgn;
  return String(va).localeCompare(String(vb)) * sgn;
}

export function UtilizationTable({ rows, loading, initialSort }: Props) {
  const [sortKey, setSortKey] = useState<InsightsSortKey>(initialSort?.key ?? "busy_pct");
  const [sortDir, setSortDir] = useState<"asc" | "desc">(initialSort?.dir ?? "desc");

  const sorted = useMemo(() => {
    const a = [...rows];
    a.sort((x, y) => compare(x, y, sortKey, sortDir));
    return a;
  }, [rows, sortKey, sortDir]);

  function clickHeader(k: InsightsSortKey) {
    if (k === sortKey) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(k);
      // 数值列默认 desc(最大优先);hostname 默认 asc
      setSortDir(COLS.find((c) => c.key === k)?.numeric ? "desc" : "asc");
    }
  }

  return (
    <section
      data-testid="utilization-table"
      className="bg-surface border border-border rounded-md overflow-hidden"
    >
      <div className="flex items-baseline justify-between px-3 sm:px-4 py-2 border-b border-border">
        <h3 className="text-sm font-semibold">利用率排行</h3>
        <span className="text-[11px] text-fg-muted">
          {loading ? "加载中…" : `共 ${rows.length} 台`}
        </span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-surface-2 text-fg-muted">
            <tr>
              <th className="text-right px-2 py-1.5 w-10 tabular-nums">#</th>
              {COLS.map((c) => {
                const active = c.key === sortKey;
                return (
                  <th
                    key={c.key}
                    className={`px-2 py-1.5 ${
                      c.numeric ? "text-right" : "text-left"
                    } cursor-pointer select-none hover:text-fg`}
                    data-testid={`col-${c.key}`}
                    onClick={() => clickHeader(c.key)}
                  >
                    <span className={active ? "text-fg font-semibold" : undefined}>
                      {c.label}
                      {active && (
                        <Icon
                          as={sortDir === "asc" ? ArrowUp : ArrowDown}
                          size={12}
                          className="inline ml-0.5 align-text-bottom"
                        />
                      )}
                    </span>
                  </th>
                );
              })}
              <th className="px-2 py-1.5 text-left">TOP USER</th>
            </tr>
          </thead>
          <tbody>
            {sorted.length === 0 && !loading && (
              <tr>
                <td
                  colSpan={COLS.length + 2}
                  className="px-3 py-6 text-center text-fg-muted"
                >
                  没有匹配的主机
                </td>
              </tr>
            )}
            {sorted.map((r, i) => (
              <tr
                key={r.host_id}
                className="border-t border-border hover:bg-surface-2/60"
                data-testid={`row-${r.host_id}`}
              >
                <td className="px-2 py-1.5 text-right tabular-nums text-fg-muted">{i + 1}</td>
                <td className="px-2 py-1.5">
                  <Link
                    to={`/hosts/${r.host_id}`}
                    className="text-accent hover:underline truncate"
                  >
                    {r.hostname}
                  </Link>
                  {r.tags?.length > 0 && (
                    <span className="ml-1.5 text-[10px] text-fg-muted">
                      {r.tags.slice(0, 2).join(", ")}
                    </span>
                  )}
                </td>
                {COLS.slice(1).map((c) => (
                  <td
                    key={c.key}
                    className="px-2 py-1.5 text-right tabular-nums"
                    data-testid={`cell-${r.host_id}-${c.key}`}
                  >
                    {c.fmt ? c.fmt(r) : "—"}
                  </td>
                ))}
                <td className="px-2 py-1.5 text-fg-muted truncate max-w-[12rem]">
                  {r.top_user || "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
