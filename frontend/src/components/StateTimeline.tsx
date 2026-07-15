import { useMemo, type MouseEvent } from "react";
import type {
  OverlayEntry,
  State,
  TimelineSegment,
  TimelineBuckets,
  Window,
} from "../types";
import { stateLabel, loginHeatColor, rebootHeatColor } from "../lib/states";
import { formatDuration, formatTsShort } from "../lib/format";
import { CellTooltip, useCellTooltip } from "./ui/CellTooltip";

interface Props {
  segments: TimelineSegment[];
  buckets?: TimelineBuckets;
  window?: Window;
  onWindowChange?: (w: Window) => void;
  overlayEntries?: OverlayEntry[];
}

const WINDOWS: Window[] = ["24h", "7d", "30d"];

const STATE_COLOR: Record<State, string> = {
  BUSY: "var(--state-busy)",
  OCCUPIED: "var(--state-occupied)",
  IDLE_R: "var(--state-idle)",
  FREE: "var(--state-free)",
  UNREACH: "var(--state-unreach)",
  AUTHFAIL: "var(--state-authfail)",
};

// 中文星期/月份格式化:不依赖 Intl,避免 jsdom 跨 locale 漂移。
const WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];

function pad2(n: number): string {
  return n.toString().padStart(2, "0");
}

/** 桶左边界 ts(epoch sec)→ 中文标签,按窗口规则。 */
function bucketLabel(ts: number, win: Window): string {
  const d = new Date(ts * 1000);
  if (win === "24h") return `${pad2(d.getHours())}:00`;
  if (win === "7d") return WEEKDAYS[d.getDay()];
  // 30d
  return `${d.getMonth() + 1}/${d.getDate()}`;
}

/** "周一 14:00 – 15:00" / "5月29日" 这类 hover 头。 */
function bucketRangeLabel(startTs: number, bucketSec: number, win: Window): string {
  const d = new Date(startTs * 1000);
  if (win === "24h" || win === "7d") {
    const wd = WEEKDAYS[d.getDay()];
    const h0 = pad2(d.getHours());
    const end = new Date((startTs + bucketSec) * 1000);
    const h1 = pad2(end.getHours());
    return `${wd} ${h0}:00 – ${h1}:00`;
  }
  return `${d.getMonth() + 1}月${d.getDate()}日`;
}

/** 桶时间(精确到分钟,用于重启 tooltip 标题) */
function bucketMinuteLabel(ts: number): string {
  const d = new Date(ts * 1000);
  const wd = WEEKDAYS[d.getDay()];
  return `${wd} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

/** 用于登录明细行的"hh:mm" */
function loginTimeLabel(ts: number): string {
  const d = new Date(ts * 1000);
  return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

interface HeatRowProps {
  buckets: TimelineBuckets;
  variant: "login" | "reboot";
  onCellEnter: (rect: DOMRect, idx: number) => void;
  onCellLeave: () => void;
  testIdPrefix: string;
  ariaLabel: string;
}

function HeatRow({
  buckets,
  variant,
  onCellEnter,
  onCellLeave,
  testIdPrefix,
  ariaLabel,
}: HeatRowProps) {
  const counts = variant === "login" ? buckets.login : buckets.reboot;
  const max = Math.max(1, ...counts);
  const colorFn = variant === "login" ? loginHeatColor : rebootHeatColor;

  function handleOver(e: MouseEvent<HTMLDivElement>) {
    const cell = (e.target as HTMLElement).closest<HTMLElement>("[data-idx]");
    if (!cell) return;
    onCellEnter(cell.getBoundingClientRect(), Number(cell.dataset.idx));
  }

  return (
    <div
      role="img"
      aria-label={ariaLabel}
      data-testid={testIdPrefix}
      className="relative flex items-stretch h-[14px] rounded-[2px] overflow-hidden bg-border/30 w-full gap-0"
      onMouseOver={handleOver}
      onMouseLeave={onCellLeave}
    >
      {counts.map((c, i) => (
        <div
          key={i}
          data-idx={i}
          data-testid={`${testIdPrefix}-cell-${i}`}
          className="flex-1"
          style={{ backgroundColor: colorFn(c, max, false) }}
        />
      ))}
    </div>
  );
}

interface AxisProps {
  buckets: TimelineBuckets;
  win: Window;
}

function AxisRow({ buckets, win }: AxisProps) {
  // 24h 每 6h 一个;7d 每天一个;30d 每 5 天一个。
  const labels = useMemo(() => {
    const out: { left: number; text: string }[] = [];
    const { count, bucket_sec, start_ts } = buckets;
    let step: number;
    if (win === "24h") step = 6;
    else if (win === "7d") step = 24;
    else step = 5;
    for (let i = 0; i < count; i += step) {
      const ts = start_ts + i * bucket_sec;
      out.push({ left: (i / count) * 100, text: bucketLabel(ts, win) });
    }
    out.push({ left: 100, text: "今天" });
    return out;
  }, [buckets, win]);

  return (
    <div
      data-testid="timeline-axis"
      className="relative ml-[66px] mt-1.5 h-[14px] text-[9px] text-fg-subtle font-mono tracking-[0.12em]"
    >
      {labels.map((l, i) => (
        <span
          key={i}
          className="absolute whitespace-nowrap"
          style={{
            left: `${l.left}%`,
            transform:
              l.left === 0
                ? "translateX(0)"
                : l.left === 100
                  ? "translateX(-100%)"
                  : "translateX(-50%)",
          }}
        >
          {l.text}
        </span>
      ))}
    </div>
  );
}

interface StateBandProps {
  segments: TimelineSegment[];
}

function StateBand({ segments }: StateBandProps) {
  const total = segments.reduce((s, x) => s + x.duration_sec, 0);
  if (total <= 0) {
    return (
      <div className="relative h-[18px] rounded-[2px] bg-border/30 w-full" />
    );
  }
  let acc = 0;
  return (
    <div
      data-testid="timeline-state-band"
      className="relative h-[18px] rounded-[2px] overflow-hidden bg-border/30 w-full"
    >
      {segments.map((seg, i) => {
        const x = (acc / total) * 100;
        const w = (seg.duration_sec / total) * 100;
        acc += seg.duration_sec;
        return (
          <div
            key={i}
            data-testid={`timeline-seg-${i}`}
            data-state={seg.state}
            className="absolute top-0 bottom-0"
            style={{
              left: `${x}%`,
              width: `${w}%`,
              backgroundColor: STATE_COLOR[seg.state],
              opacity: seg.state === "FREE" ? 0.55 : 0.85,
            }}
            title={`${seg.state} · ${formatDuration(seg.duration_sec)}`}
          />
        );
      })}
    </div>
  );
}

interface PositionedReservation {
  entry: OverlayEntry;
  sourceIndex: number;
  leftPct: number;
  widthPct: number;
}

function positionReservationsInRange(
  entries: OverlayEntry[],
  windowStart: number,
  windowEnd: number,
): PositionedReservation[] {
  const span = windowEnd - windowStart;
  if (span <= 0) return [];

  return entries.flatMap((entry, sourceIndex) => {
    if (entry.end_ts <= entry.start_ts) return [];
    const start = Math.max(entry.start_ts, windowStart);
    const end = Math.min(entry.end_ts, windowEnd);
    if (end <= start) return [];
    return [{
      entry,
      sourceIndex,
      leftPct: ((start - windowStart) / span) * 100,
      widthPct: ((end - start) / span) * 100,
    }];
  });
}

function positionReservations(
  entries: OverlayEntry[],
  buckets: TimelineBuckets,
): PositionedReservation[] {
  return positionReservationsInRange(
    entries,
    buckets.start_ts,
    buckets.start_ts + buckets.count * buckets.bucket_sec,
  );
}

interface ReservationBandProps {
  reservations: PositionedReservation[];
  onEnter: (rect: DOMRect, entry: OverlayEntry) => void;
  onLeave: () => void;
  testId?: string;
  itemTestIdPrefix?: string;
}

function ReservationBand({
  reservations,
  onEnter,
  onLeave,
  testId = "timeline-reservation-band",
  itemTestIdPrefix = "timeline-reservation",
}: ReservationBandProps) {
  return (
    <div
      data-testid={testId}
      className="relative h-[18px] w-full overflow-hidden rounded-[2px] bg-border/30"
    >
      {reservations.map(({ entry, sourceIndex, leftPct, widthPct }) => (
        <button
          key={`${entry.start_ts}-${entry.end_ts}-${sourceIndex}`}
          type="button"
          data-testid={`${itemTestIdPrefix}-${sourceIndex}`}
          aria-label={`${entry.label} · ${entry.detail}`}
          className="absolute inset-y-0 flex min-w-0 items-center justify-center overflow-hidden
                     whitespace-nowrap rounded-[2px] border border-[#7C8CFF]/90 bg-[#7C8CFF]/25
                     p-0 font-mono text-[9px] font-semibold text-[#C7CEFF]
                     shadow-[inset_0_0_8px_rgba(124,140,255,.18)]
                     focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#A9B4FF]"
          style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
          onMouseEnter={(event) => onEnter(event.currentTarget.getBoundingClientRect(), entry)}
          onMouseLeave={onLeave}
          onFocus={(event) => onEnter(event.currentTarget.getBoundingClientRect(), entry)}
          onBlur={onLeave}
        >
          <span className="block min-w-0 overflow-hidden text-ellipsis px-1">{entry.label}</span>
        </button>
      ))}
    </div>
  );
}

export function StateTimeline({
  segments,
  buckets,
  window: win,
  onWindowChange,
  overlayEntries = [],
}: Props) {
  const { tip, show, hide } = useCellTooltip();

  if (segments.length === 0 && (!buckets || buckets.count === 0)) {
    return (
      <div
        data-testid="timeline-empty"
        className="text-fg-muted text-sm py-4 bg-surface border border-border rounded-lg shadow-panel px-3"
      >
        暂无时间线数据
      </div>
    );
  }

  const winFinal: Window = win ?? "7d";
  const hasBuckets = !!buckets && buckets.count > 0;
  const reservations = hasBuckets && buckets
    ? positionReservations(overlayEntries, buckets)
    : [];
  const historyEnd = hasBuckets && buckets
    ? buckets.start_ts + buckets.count * buckets.bucket_sec
    : 0;
  const upcomingEnd = historyEnd + 7 * 86400;
  const upcomingReservations = historyEnd > 0
    ? positionReservationsInRange(overlayEntries, historyEnd, upcomingEnd)
    : [];

  function showReservation(rect: DOMRect, entry: OverlayEntry) {
    show(
      rect,
      <span className="flex flex-col gap-0.5 text-[11px]">
        <span className="font-semibold text-fg">{entry.label}</span>
        {entry.detail && <span className="text-fg-muted">{entry.detail}</span>}
        <span className="font-mono text-[10px] text-fg-subtle">
          {formatTsShort(entry.start_ts)} – {formatTsShort(entry.end_ts)}
        </span>
      </span>,
    );
  }

  return (
    <div
      data-testid="state-timeline"
      className="relative bg-surface border border-border rounded-lg p-3 pt-9 shadow-panel"
    >
      {/* 左上窗口控件 */}
      {win && onWindowChange && (
        <div className="absolute left-3 top-3 z-10 inline-flex items-center bg-bg/80 border border-border rounded-md overflow-hidden">
          {WINDOWS.map((w) => {
            const active = win === w;
            return (
              <button
                key={w}
                type="button"
                data-testid={`timeline-window-${w}`}
                aria-pressed={active}
                onClick={() => onWindowChange(w)}
                className={[
                  "px-2 py-0.5 font-mono text-[10px] uppercase tracking-[0.14em] transition-colors",
                  active
                    ? "text-accent shadow-[inset_0_-2px_0_var(--accent)]"
                    : "text-fg-muted hover:text-fg",
                ].join(" ")}
              >
                {w}
              </button>
            );
          })}
        </div>
      )}

      {upcomingReservations.length > 0 && (
        <section
          data-testid="timeline-upcoming-reservations"
          aria-label="未来七天预订"
          className="mb-3 rounded-md border border-[#7C8CFF]/25 bg-[#7C8CFF]/[0.06] px-2.5 py-2"
        >
          <div className="mb-1.5 flex items-center justify-between font-mono text-[9px] tracking-[0.14em] text-fg-muted">
            <span>未来预订 · 7D</span>
            <span>NOW → +7D</span>
          </div>
          <ReservationBand
            reservations={upcomingReservations}
            onEnter={showReservation}
            onLeave={hide}
            testId="timeline-upcoming-reservation-band"
            itemTestIdPrefix="timeline-upcoming-reservation"
          />
          <div className="relative mt-1 h-3 font-mono text-[8px] text-fg-subtle">
            {[0, 1, 3, 5, 7].map((day) => (
              <span
                key={day}
                className="absolute whitespace-nowrap"
                style={{
                  left: `${(day / 7) * 100}%`,
                  transform: day === 0 ? undefined : day === 7 ? "translateX(-100%)" : "translateX(-50%)",
                }}
              >
                {day === 0 ? "NOW" : `+${day}D`}
              </span>
            ))}
          </div>
        </section>
      )}

      {hasBuckets && buckets && (
        <div data-testid="timeline-tracks" className="relative flex flex-col gap-1.5">
          {reservations.length > 0 && (
            <div
              data-testid="timeline-reservation-row"
              className="grid grid-cols-[56px_1fr] items-center gap-2.5"
            >
              <div className="text-right text-[9px] text-fg-muted font-mono tracking-[0.16em] uppercase">
                预订
              </div>
              <ReservationBand
                reservations={reservations}
                onEnter={showReservation}
                onLeave={hide}
              />
            </div>
          )}

          {/* 登录行 */}
          <div className="grid grid-cols-[56px_1fr] items-center gap-2.5">
            <div className="text-right text-[9px] text-fg-muted font-mono tracking-[0.16em] uppercase">
              登录
            </div>
            <HeatRow
              buckets={buckets}
              variant="login"
              testIdPrefix="timeline-login-row"
              ariaLabel="login frequency"
              onCellEnter={(rect, i) => {
                const c = buckets.login[i] ?? 0;
                const startTs = buckets.start_ts + i * buckets.bucket_sec;
                const detail = buckets.login_detail?.[i] ?? [];
                const overflow = buckets.login_overflow?.[i] ?? 0;
                show(
                  rect,
                  <span className="flex flex-col gap-0.5 text-[11px]">
                    <span className="text-fg-muted">
                      {bucketRangeLabel(startTs, buckets.bucket_sec, winFinal)}
                    </span>
                    <span className="flex items-center gap-1.5">
                      <span
                        className="inline-block h-1.5 w-1.5 rounded-full"
                        style={{ background: "var(--state-busy)" }}
                      />
                      <span className="text-fg">{c} 次登录</span>
                    </span>
                    {detail.length > 0 && (
                      <span className="flex flex-col text-[10px] text-fg-muted pt-0.5">
                        {detail.map((d, k) => (
                          <span key={k}>
                            {d.user} · {loginTimeLabel(d.login_ts)}
                          </span>
                        ))}
                        {overflow > 0 && (
                          <span className="text-accent">+{overflow} more</span>
                        )}
                      </span>
                    )}
                  </span>,
                );
              }}
              onCellLeave={hide}
            />
          </div>

          {/* 重启行 */}
          <div className="grid grid-cols-[56px_1fr] items-center gap-2.5">
            <div className="text-right text-[9px] text-fg-muted font-mono tracking-[0.16em] uppercase">
              重启
            </div>
            <HeatRow
              buckets={buckets}
              variant="reboot"
              testIdPrefix="timeline-reboot-row"
              ariaLabel="reboot frequency"
              onCellEnter={(rect, i) => {
                const c = buckets.reboot[i] ?? 0;
                const startTs = buckets.start_ts + i * buckets.bucket_sec;
                show(
                  rect,
                  <span className="flex flex-col gap-0.5 text-[11px]">
                    <span className="text-fg-muted">
                      {bucketMinuteLabel(startTs)}
                    </span>
                    <span className="flex items-center gap-1.5">
                      <span
                        className="inline-block h-1.5 w-1.5 rounded-full"
                        style={{ background: "#3B82F6" }}
                      />
                      <span className="text-fg">{c} 次重启</span>
                    </span>
                  </span>,
                );
              }}
              onCellLeave={hide}
            />
          </div>

          {/* 状态行 */}
          <div className="grid grid-cols-[56px_1fr] items-center gap-2.5">
            <div className="text-right text-[9px] text-fg-muted font-mono tracking-[0.16em] uppercase">
              状态
            </div>
            <StateBand segments={segments} />
          </div>

          {/* NOW 红虚线:贴右边贯穿全部可见轨道 */}
          <div
            data-testid="timeline-now"
            aria-hidden
            className="pointer-events-none absolute right-0 top-0 bottom-0"
            style={{ borderRight: "1px dashed var(--state-busy)" }}
          >
            <span className="absolute -top-3 -right-1 text-[8px] tracking-[0.18em] font-mono"
              style={{ color: "var(--state-busy)" }}>
              NOW
            </span>
          </div>
        </div>
      )}

      {/* buckets 缺失时的优雅降级:仅状态行 */}
      {!hasBuckets && segments.length > 0 && (
        <StateBand segments={segments} />
      )}

      {hasBuckets && buckets && <AxisRow buckets={buckets} win={winFinal} />}

      {hasBuckets && buckets && (
        <div className="mt-2.5 pt-2 border-t border-dashed border-border flex flex-wrap gap-x-3.5 gap-y-1 text-[9px] uppercase tracking-[0.1em] text-fg-muted">
          {reservations.length > 0 && (
            <LegendSwatch color="#7C8CFF" label="预订占用" opacity={0.7} />
          )}
          <LegendRamp variant="login" label="登录(色深=频次)" />
          <LegendRamp variant="reboot" label="重启" />
          <LegendSwatch color="var(--state-busy)" label={stateLabel("BUSY")} />
          <LegendSwatch
            color="var(--state-occupied)"
            label={stateLabel("OCCUPIED")}
          />
          <LegendSwatch color="var(--state-idle)" label={stateLabel("IDLE_R")} />
          <LegendSwatch
            color="var(--state-free)"
            label={stateLabel("FREE")}
            opacity={0.55}
          />
          <LegendSwatch
            color="var(--state-unreach)"
            label={stateLabel("UNREACH")}
          />
          <LegendSwatch
            color="var(--state-authfail)"
            label={stateLabel("AUTHFAIL")}
          />
        </div>
      )}

      <CellTooltip tip={tip} />
    </div>
  );
}

function LegendSwatch({
  color,
  label,
  opacity = 1,
}: {
  color: string;
  label: string;
  opacity?: number;
}) {
  return (
    <span className="inline-flex items-center gap-1">
      <span
        className="inline-block h-2.5 w-2.5 rounded-[2px]"
        style={{ backgroundColor: color, opacity }}
      />
      <span>{label}</span>
    </span>
  );
}

function LegendRamp({
  variant,
  label,
}: {
  variant: "login" | "reboot";
  label: string;
}) {
  const fn = variant === "login" ? loginHeatColor : rebootHeatColor;
  const stops = variant === "login" ? [0, 1, 2, 3, 4] : [0, 1, 2, 3];
  const max = stops[stops.length - 1];
  return (
    <span className="inline-flex items-center gap-1">
      <span className="inline-flex">
        {stops.map((c, i) => (
          <span
            key={i}
            className="inline-block h-2.5 w-2"
            style={{
              backgroundColor: c === 0 ? "rgba(31,48,54,.30)" : fn(c, max, false),
            }}
          />
        ))}
      </span>
      <span>{label}</span>
    </span>
  );
}
