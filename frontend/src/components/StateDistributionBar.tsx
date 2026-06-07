import type { InsightsSummary } from "../types";

interface Props {
  summary?: InsightsSummary;
  loading?: boolean;
}

interface Seg {
  key: string;
  label: string;
  v: number;
  color: string;
}

// 从 summary 推 5 段近似口径(BUSY、在用、空跑、空闲、失联)。
// busy / occupancy / waste / online 四个比例都是占"在线时长"的;离线段用 100 - online。
function deriveSegs(s: InsightsSummary): Seg[] {
  const busy = s.busy_pct ?? 0;
  const occOnly = Math.max(0, (s.occupancy_pct ?? 0) - busy); // OCCUPIED 单独
  const idleR = Math.max(0, (s.waste_pct ?? 0) - occOnly); // 空跑
  const online = s.online_pct ?? 0;
  const free = Math.max(0, online - busy - occOnly - idleR);
  const offline = Math.max(0, 100 - online);
  return [
    { key: "BUSY", label: "占用", v: busy, color: "var(--state-busy, #f43f5e)" },
    { key: "OCCUPIED", label: "在用", v: occOnly, color: "var(--state-occupied, #f97316)" },
    { key: "IDLE_R", label: "空跑", v: idleR, color: "var(--state-idle, #38bdf8)" },
    { key: "FREE", label: "空闲", v: free, color: "var(--state-free, #10b981)" },
    { key: "OFFLINE", label: "失联", v: offline, color: "var(--state-unreach, #475569)" },
  ];
}

export function StateDistributionBar({ summary, loading }: Props) {
  const segs: Seg[] = summary
    ? deriveSegs(summary)
    : [{ key: "EMPTY", label: "—", v: 100, color: "var(--surface-2, #1e293b)" }];

  return (
    <section
      data-testid="state-distribution-bar"
      className="bg-surface border border-border rounded-md p-3 sm:p-4"
    >
      <div className="flex items-baseline justify-between mb-2 sm:mb-3">
        <h3 className="text-sm font-semibold">全池状态分布(窗口内时间占比)</h3>
        <span className="text-[11px] text-fg-muted">
          {loading ? "加载中…" : `${summary?.host_count ?? 0} 台主机`}
        </span>
      </div>
      <div className="flex h-8 rounded-md overflow-hidden border border-border">
        {segs.map((g) => (
          <div
            key={g.key}
            data-testid={`seg-${g.key}`}
            title={`${g.label} ${g.v.toFixed(1)}%`}
            className="flex items-center justify-center text-[11px] font-semibold text-white truncate min-w-0"
            style={{ width: `${g.v}%`, background: g.color }}
          >
            {g.v >= 4 ? `${g.v.toFixed(1)}%` : ""}
          </div>
        ))}
      </div>
      <div className="flex flex-wrap gap-3 mt-2 text-xs text-fg-muted">
        {segs.map((g) => (
          <span key={g.key} className="inline-flex items-center gap-1.5">
            <span
              className="inline-block w-2.5 h-2.5 rounded-sm"
              style={{ background: g.color }}
            />
            {g.label}
            <span className="text-fg tabular-nums">{g.v.toFixed(1)}%</span>
          </span>
        ))}
      </div>
    </section>
  );
}
