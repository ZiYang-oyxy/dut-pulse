import type { InsightsSummary } from "../types";

interface Props {
  summary?: InsightsSummary;
  loading?: boolean;
}

function fmtPct(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  return `${v.toFixed(1)}%`;
}

const CARDS: Array<{
  key: keyof InsightsSummary;
  label: string;
  color: string;
  hint: string;
}> = [
  {
    key: "host_count",
    label: "主机数",
    color: "var(--accent)",
    hint: "符合当前筛选的启用主机",
  },
  {
    key: "busy_pct",
    label: "BUSY",
    color: "var(--state-busy, #ef4444)",
    hint: "占用率(在线时长口径)",
  },
  {
    key: "occupancy_pct",
    label: "OCCUPANCY",
    color: "var(--state-occupied, #f59e0b)",
    hint: "BUSY + OCCUPIED",
  },
  {
    key: "waste_pct",
    label: "WASTE",
    color: "var(--state-idle-r, #6366f1)",
    hint: "OCCUPIED + IDLE_R(占而不用)",
  },
  {
    key: "online_pct",
    label: "ONLINE",
    color: "var(--state-free, #10b981)",
    hint: "数据质量:在线样本占比",
  },
];

export function InsightsSummary({ summary, loading }: Props) {
  return (
    <section
      data-testid="insights-summary"
      className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-5 gap-2 sm:gap-3"
    >
      {CARDS.map((c) => {
        const raw = summary?.[c.key] as number | null | undefined;
        const display =
          c.key === "host_count"
            ? raw === undefined
              ? "—"
              : String(raw)
            : fmtPct(raw as number | null | undefined);
        return (
          <div
            key={c.key}
            className="bg-surface border border-border rounded-md p-2.5 sm:p-3 flex flex-col gap-0.5"
            data-testid={`summary-${String(c.key)}`}
            title={c.hint}
          >
            <div
              className="text-[11px] uppercase tracking-wide font-semibold"
              style={{ color: c.color }}
            >
              {c.label}
            </div>
            <div className="text-xl sm:text-2xl font-bold tabular-nums">
              {loading ? "…" : display}
            </div>
            <div className="text-[10px] text-fg-muted hidden sm:block">{c.hint}</div>
          </div>
        );
      })}
    </section>
  );
}
