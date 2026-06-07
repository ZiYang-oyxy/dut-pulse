import { useMemo } from "react";
import type { InsightsDailyPoint } from "../types";

interface Props {
  days?: InsightsDailyPoint[];
  loading?: boolean;
}

const DOW_LABELS = ["一", "二", "三", "四", "五", "六", "日"];

function colorFor(v: number | null): string {
  if (v === null || v === undefined) return "rgba(255,255,255,0.04)";
  const t = Math.max(0, Math.min(100, v)) / 100;
  const alpha = 0.12 + t * 0.78;
  return `rgba(239, 68, 68, ${alpha.toFixed(3)})`;
}

// dow: JS 0=Sun..6=Sat;转 0=Mon..6=Sun
function mondayDow(jsDow: number): number {
  return jsDow === 0 ? 6 : jsDow - 1;
}

interface Cell {
  date: string | null;
  v: number | null;
}

interface MonthLabel {
  weekIdx: number;
  text: string;
}

interface BuiltGrid {
  weeks: number;
  cells: Cell[][]; // [weekIdx][dow0..6]
  monthLabels: MonthLabel[];
}

function buildGrid(days: InsightsDailyPoint[]): BuiltGrid {
  if (days.length === 0) return { weeks: 0, cells: [], monthLabels: [] };
  // 用日期字符串解析,避免 Date 时区漂移 — 当作"本地日"对齐
  const map = new Map<string, InsightsDailyPoint>();
  days.forEach((d) => map.set(d.date, d));

  // 起止 — 从最早一日所在周一开始到最后一日所在周日为止
  const sorted = [...days].sort((a, b) => a.date.localeCompare(b.date));
  const first = parseDate(sorted[0].date);
  const last = parseDate(sorted[sorted.length - 1].date);
  const startMon = new Date(first);
  startMon.setUTCDate(first.getUTCDate() - mondayDow(first.getUTCDay()));
  const endSun = new Date(last);
  endSun.setUTCDate(last.getUTCDate() + (6 - mondayDow(last.getUTCDay())));
  const totalDays = Math.round((endSun.getTime() - startMon.getTime()) / 86400000) + 1;
  const weeks = Math.ceil(totalDays / 7);

  const cells: Cell[][] = Array.from({ length: weeks }, () =>
    Array.from({ length: 7 }, () => ({ date: null, v: null })),
  );
  const monthLabels: MonthLabel[] = [];
  let lastMonth = -1;
  for (let i = 0; i < totalDays; i++) {
    const cur = new Date(startMon);
    cur.setUTCDate(startMon.getUTCDate() + i);
    const w = Math.floor(i / 7);
    const r = i % 7;
    const dateStr = formatDate(cur);
    const point = map.get(dateStr);
    cells[w][r] = { date: dateStr, v: point?.occupancy_pct ?? null };
    if (r === 0) {
      const m = cur.getUTCMonth() + 1;
      if (m !== lastMonth) {
        monthLabels.push({ weekIdx: w, text: `${m}月` });
        lastMonth = m;
      }
    }
  }
  return { weeks, cells, monthLabels };
}

function parseDate(s: string): Date {
  const [y, m, d] = s.split("-").map((x) => parseInt(x, 10));
  return new Date(Date.UTC(y, m - 1, d));
}

function formatDate(d: Date): string {
  const y = d.getUTCFullYear();
  const m = String(d.getUTCMonth() + 1).padStart(2, "0");
  const dd = String(d.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${dd}`;
}

const CELL_PX = 16;
const GAP_PX = 3;

export function CalendarHeatmap({ days, loading }: Props) {
  const grid = useMemo(() => buildGrid(days ?? []), [days]);

  return (
    <section
      data-testid="calendar-heatmap"
      className="bg-surface border border-border rounded-md p-3 sm:p-4 h-full flex flex-col"
    >
      <div className="flex items-baseline justify-between mb-2 sm:mb-3">
        <h3 className="text-sm font-semibold">日历热力(每日占用率)</h3>
        <span className="text-[11px] text-fg-muted">
          {loading
            ? "加载中…"
            : days && days.length > 0
              ? `${days[0].date} → ${days[days.length - 1].date}`
              : "无数据"}
        </span>
      </div>

      {loading ? (
        <div className="text-fg-muted text-sm py-8 text-center">加载中…</div>
      ) : grid.weeks === 0 ? (
        <div className="text-fg-muted text-sm py-8 text-center">窗口内没有日聚合数据</div>
      ) : (
        <div className="overflow-x-auto">
          <div className="flex gap-1.5 items-start">
            {/* 周几标签 */}
            <div
              className="grid"
              style={{
                gridTemplateRows: `repeat(7, ${CELL_PX}px)`,
                gap: `${GAP_PX}px`,
                marginTop: 16,
              }}
            >
              {DOW_LABELS.map((n) => (
                <div
                  key={n}
                  className="text-[10px] text-fg-muted text-right pr-1"
                  style={{ lineHeight: `${CELL_PX}px` }}
                >
                  {n}
                </div>
              ))}
            </div>
            <div>
              {/* 月份标签 */}
              <div
                className="grid mb-0.5 text-[10px] text-fg-muted"
                style={{
                  gridTemplateColumns: `repeat(${grid.weeks}, ${CELL_PX}px)`,
                  gap: `${GAP_PX}px`,
                  height: 14,
                }}
              >
                {Array.from({ length: grid.weeks }, (_, w) => {
                  const lbl = grid.monthLabels.find((m) => m.weekIdx === w);
                  return (
                    <div key={w} className="whitespace-nowrap">
                      {lbl?.text ?? ""}
                    </div>
                  );
                })}
              </div>
              {/* 单元格 */}
              <div
                className="grid"
                style={{
                  gridTemplateColumns: `repeat(${grid.weeks}, ${CELL_PX}px)`,
                  gridTemplateRows: `repeat(7, ${CELL_PX}px)`,
                  gridAutoFlow: "column",
                  gap: `${GAP_PX}px`,
                }}
              >
                {grid.cells.flatMap((week, wIdx) =>
                  week.map((c, rIdx) => (
                    <div
                      key={`c-${wIdx}-${rIdx}`}
                      data-testid={`cal-cell-${wIdx}-${rIdx}`}
                      className="rounded-sm"
                      style={{
                        width: CELL_PX,
                        height: CELL_PX,
                        background: colorFor(c.v),
                      }}
                      title={
                        c.date
                          ? c.v === null
                            ? `${c.date} · 无数据`
                            : `${c.date} · ${c.v.toFixed(1)}%`
                          : ""
                      }
                    />
                  )),
                )}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-1.5 mt-3 text-[11px] text-fg-muted">
            <span>占用率</span>
            <span>低</span>
            {[5, 25, 50, 75, 95].map((v) => (
              <span
                key={v}
                className="inline-block rounded-sm"
                style={{ width: 14, height: 14, background: colorFor(v) }}
              />
            ))}
            <span>高</span>
          </div>
        </div>
      )}
    </section>
  );
}
