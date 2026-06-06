import { useMemo, useState } from "react";
import type { InsightsHeatmapCell } from "../types";

interface Props {
  cells: InsightsHeatmapCell[];
  tz: string;
  loading?: boolean;
}

const DOW_NAMES = ["", "周一", "周二", "周三", "周四", "周五", "周六", "周日"];

// 4 级色阶基于 occupancy_pct
function colorForPct(v: number | null): string {
  if (v === null) return "rgba(255,255,255,0.04)"; // empty cell
  // 0..100 -> opacity 0.10..0.95 over accent red
  const t = Math.max(0, Math.min(100, v)) / 100;
  const alpha = 0.12 + t * 0.78;
  return `rgba(239, 68, 68, ${alpha.toFixed(3)})`; // red-500 ramp
}

export function HeatmapWeekHour({ cells, tz, loading }: Props) {
  const grid = useMemo(() => {
    const m = new Map<string, InsightsHeatmapCell>();
    for (const c of cells) m.set(`${c.dow}-${c.hour}`, c);
    return m;
  }, [cells]);

  const [hover, setHover] = useState<{ dow: number; hour: number } | null>(null);
  const hoverCell = hover ? grid.get(`${hover.dow}-${hover.hour}`) : null;

  return (
    <section
      data-testid="heatmap-week-hour"
      className="bg-surface border border-border rounded-md p-3 sm:p-4"
    >
      <div className="flex items-baseline justify-between mb-2 sm:mb-3">
        <h3 className="text-sm font-semibold">时段热力(全池 occupancy%)</h3>
        <span className="text-[11px] text-fg-muted">时区 {tz}</span>
      </div>

      {loading ? (
        <div className="text-fg-muted text-sm py-8 text-center">加载中…</div>
      ) : (
        <div className="overflow-x-auto">
          <div className="inline-grid gap-[2px]" style={{ gridTemplateColumns: "auto repeat(24, minmax(14px, 1fr))" }}>
            {/* header row */}
            <div />
            {Array.from({ length: 24 }, (_, h) => (
              <div
                key={`hh-${h}`}
                className="text-[10px] text-fg-muted text-center tabular-nums"
                style={{ minWidth: 14 }}
              >
                {h % 2 === 0 ? h.toString().padStart(2, "0") : ""}
              </div>
            ))}

            {/* 7 rows */}
            {Array.from({ length: 7 }, (_, i) => i + 1).map((dow) => (
              <Row
                key={`row-${dow}`}
                dow={dow}
                grid={grid}
                onHover={(h) => setHover({ dow, hour: h })}
                onLeave={() => setHover(null)}
              />
            ))}
          </div>
        </div>
      )}

      <div className="mt-3 flex items-center gap-3 text-[11px] text-fg-muted flex-wrap">
        <span>占用率</span>
        <span>0%</span>
        <span className="inline-flex gap-[2px]">
          {[0, 25, 50, 75, 100].map((v) => (
            <span
              key={v}
              className="inline-block"
              style={{ width: 18, height: 12, background: colorForPct(v), borderRadius: 2 }}
            />
          ))}
        </span>
        <span>100%</span>
        {hoverCell && (
          <span className="ml-auto tabular-nums" data-testid="heatmap-hover-readout">
            {DOW_NAMES[hoverCell.dow]} {hoverCell.hour.toString().padStart(2, "0")}:00
            {" · "}
            {hoverCell.occupancy_pct === null
              ? "无数据"
              : `${hoverCell.occupancy_pct.toFixed(1)}%`}
            {" · "}
            {hoverCell.sample_count} 样本
          </span>
        )}
      </div>
    </section>
  );
}

interface RowProps {
  dow: number;
  grid: Map<string, InsightsHeatmapCell>;
  onHover: (h: number) => void;
  onLeave: () => void;
}

function Row({ dow, grid, onHover, onLeave }: RowProps) {
  return (
    <>
      <div className="text-[11px] text-fg-muted pr-1.5 self-center">{DOW_NAMES[dow]}</div>
      {Array.from({ length: 24 }, (_, h) => {
        const c = grid.get(`${dow}-${h}`);
        const v = c?.occupancy_pct ?? null;
        const bg = colorForPct(v);
        const titleStr =
          v === null
            ? `${DOW_NAMES[dow]} ${h.toString().padStart(2, "0")}:00 · 无数据`
            : `${DOW_NAMES[dow]} ${h.toString().padStart(2, "0")}:00 · ${v.toFixed(1)}%`;
        return (
          <div
            key={`c-${dow}-${h}`}
            data-testid={`cell-${dow}-${h}`}
            className="rounded-sm"
            style={{ background: bg, height: 22, minWidth: 14 }}
            title={titleStr}
            onMouseEnter={() => onHover(h)}
            onMouseLeave={onLeave}
          />
        );
      })}
    </>
  );
}
