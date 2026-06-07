import { useState } from "react";
import type { InsightsDailyPoint } from "../types";

interface Props {
  days?: InsightsDailyPoint[];
  loading?: boolean;
}

interface Series {
  key: keyof Pick<
    InsightsDailyPoint,
    "occupancy_pct" | "busy_pct" | "online_pct"
  >;
  color: string;
  label: string;
  dash?: string;
}

const SERIES: Series[] = [
  { key: "occupancy_pct", color: "#f97316", label: "占用率" },
  { key: "busy_pct", color: "#f43f5e", label: "占用" },
  { key: "online_pct", color: "#10b981", label: "在线率", dash: "4 4" },
];

const VIEW_W = 1100;
const VIEW_H = 220;
const PAD = { l: 36, r: 12, t: 12, b: 28 };

export function TrendLineChart({ days, loading }: Props) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const list = days ?? [];

  if (loading) {
    return (
      <section
        data-testid="trend-line-chart"
        className="bg-surface border border-border rounded-md p-3 sm:p-4"
      >
        <h3 className="text-sm font-semibold mb-2">趋势 · 占用率 / 在线率(日粒度)</h3>
        <div className="text-fg-muted text-sm py-12 text-center">加载中…</div>
      </section>
    );
  }
  if (list.length === 0) {
    return (
      <section
        data-testid="trend-line-chart"
        className="bg-surface border border-border rounded-md p-3 sm:p-4"
      >
        <h3 className="text-sm font-semibold mb-2">趋势 · 占用率 / 在线率(日粒度)</h3>
        <div className="text-fg-muted text-sm py-12 text-center">窗口内没有日聚合数据</div>
      </section>
    );
  }

  const xMax = Math.max(1, list.length - 1);
  const xOf = (i: number) => PAD.l + ((VIEW_W - PAD.l - PAD.r) * i) / xMax;
  const yOf = (v: number) => PAD.t + (VIEW_H - PAD.t - PAD.b) * (1 - v / 100);
  const pathOf = (key: Series["key"]) =>
    list
      .map((d, i) => {
        const v = d[key];
        if (v === null) return null;
        return `${i === 0 ? "M" : "L"}${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`;
      })
      .filter(Boolean)
      .join(" ");

  // 月份分隔(相邻日期 yyyy-MM 切换处)
  const monthSep: Array<{ x: number; label: string }> = [];
  for (let i = 1; i < list.length; i++) {
    if (list[i].date.slice(5, 7) !== list[i - 1].date.slice(5, 7)) {
      monthSep.push({
        x: xOf(i),
        label: `${parseInt(list[i].date.slice(5, 7), 10)}月`,
      });
    }
  }
  // 第一个月也标一下
  monthSep.unshift({
    x: xOf(0),
    label: `${parseInt(list[0].date.slice(5, 7), 10)}月`,
  });

  const hoverPt = hoverIdx !== null ? list[hoverIdx] : null;

  function onMove(e: React.MouseEvent<SVGSVGElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - rect.left) / rect.width) * VIEW_W;
    const i = Math.round(((px - PAD.l) / (VIEW_W - PAD.l - PAD.r)) * xMax);
    if (i >= 0 && i < list.length) setHoverIdx(i);
    else setHoverIdx(null);
  }

  return (
    <section
      data-testid="trend-line-chart"
      className="bg-surface border border-border rounded-md p-3 sm:p-4 h-full flex flex-col"
    >
      <div className="flex items-baseline justify-between mb-2 sm:mb-3">
        <h3 className="text-sm font-semibold">趋势 · 占用率 / 在线率(日粒度)</h3>
        <span className="text-[11px] text-fg-muted">{list.length} 天</span>
      </div>
      <svg
        viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
        className="w-full block"
        onMouseMove={onMove}
        onMouseLeave={() => setHoverIdx(null)}
        data-testid="trend-svg"
      >
        {/* y 网格 */}
        {[0, 25, 50, 75, 100].map((v) => (
          <g key={v}>
            <line
              x1={PAD.l}
              x2={VIEW_W - PAD.r}
              y1={yOf(v)}
              y2={yOf(v)}
              stroke="#1e293b"
              strokeWidth={1}
            />
            <text
              x={PAD.l - 4}
              y={yOf(v) + 3}
              fontSize={10}
              textAnchor="end"
              fill="#64748b"
            >
              {v}%
            </text>
          </g>
        ))}
        {/* 月份分隔 */}
        {monthSep.map((s, idx) => (
          <g key={`m-${idx}`}>
            {idx > 0 && (
              <line
                x1={s.x}
                x2={s.x}
                y1={PAD.t}
                y2={VIEW_H - PAD.b}
                stroke="#334155"
                strokeDasharray="2 4"
                strokeWidth={1}
              />
            )}
            <text x={s.x + 2} y={VIEW_H - PAD.b + 14} fontSize={10} fill="#64748b">
              {s.label}
            </text>
          </g>
        ))}
        {/* 系列 */}
        {SERIES.map((s) => (
          <path
            key={s.key}
            d={pathOf(s.key)}
            fill="none"
            stroke={s.color}
            strokeWidth={1.8}
            strokeDasharray={s.dash ?? ""}
            strokeLinejoin="round"
          />
        ))}
        {/* hover guide */}
        {hoverIdx !== null && (
          <line
            x1={xOf(hoverIdx)}
            x2={xOf(hoverIdx)}
            y1={PAD.t}
            y2={VIEW_H - PAD.b}
            stroke="#94a3b8"
            strokeWidth={1}
            strokeDasharray="2 2"
          />
        )}
        {hoverIdx !== null &&
          SERIES.map((s) => {
            const v = list[hoverIdx][s.key];
            if (v === null) return null;
            return (
              <circle
                key={`hp-${s.key}`}
                cx={xOf(hoverIdx)}
                cy={yOf(v)}
                r={3}
                fill={s.color}
                stroke="#0f172a"
                strokeWidth={1}
              />
            );
          })}
      </svg>
      <div className="flex items-center justify-between flex-wrap gap-3 mt-1 text-xs">
        <div className="flex gap-3 text-fg-muted">
          {SERIES.map((s) => (
            <span key={s.key} className="inline-flex items-center gap-1.5">
              <span
                className="inline-block"
                style={
                  s.dash
                    ? {
                        width: 14,
                        height: 0,
                        borderTop: `2px dashed ${s.color}`,
                      }
                    : { width: 14, height: 2, background: s.color }
                }
              />
              {s.label}
            </span>
          ))}
        </div>
        {hoverPt && (
          <div className="text-fg tabular-nums" data-testid="trend-hover-readout">
            {hoverPt.date}
            {SERIES.map((s) => {
              const v = hoverPt[s.key];
              return (
                <span key={s.key} className="ml-3" style={{ color: s.color }}>
                  {s.label} {v === null ? "—" : `${v.toFixed(1)}%`}
                </span>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}
