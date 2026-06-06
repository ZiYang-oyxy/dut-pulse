import { useRef, useState } from "react";
import type { State, TimelineSegment, SessionItem, Window } from "../types";
import { stateLabel } from "../lib/states";
import { formatDuration, formatTs } from "../lib/format";

interface Props {
  segments: TimelineSegment[];
  sessions?: SessionItem[];
  window?: Window;
  onWindowChange?: (w: Window) => void;
}

const WINDOWS: Window[] = ["24h", "7d", "30d"];

const STATE_COLOR: Record<State, string> = {
  BUSY: "var(--state-busy)",
  OCCUPIED: "var(--state-occupied)",
  IDLE_R: "var(--state-idle)",
  FREE: "var(--state-free)",
  UNREACH: "var(--state-unreach)",
};

// 临时隐藏 LOAD 折线:此处映射只是把 state 折成 0..1 的"负载强度"画线,并非真实
// load_5m,与状态带语义重叠且名实不符(P1-4)。后续若要恢复请改为消费 sample.load_5m
// 序列,或直接删除本段。当前仅保留状态带 + 会话 marker。
// const STATE_LOAD: Record<State, number> = {
//   BUSY: 0.9, OCCUPIED: 0.65, IDLE_R: 0.4, FREE: 0.1, UNREACH: 0,
// };

const W = 800;
const H = 120;
const STATE_BAND_H = 18;
const STATE_BAND_Y = H - STATE_BAND_H - 14;
const LOAD_TOP = 12;
const LOAD_H = STATE_BAND_Y - LOAD_TOP - 4;

export function StateTimeline({ segments, sessions = [], window: win, onWindowChange }: Props) {
  const [hoverX, setHoverX] = useState<number | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);

  const total = segments.reduce((s, x) => s + x.duration_sec, 0);
  const start = segments.length > 0 ? segments[0].ts : 0;
  const end = segments.length > 0 ? start + total : 0;

  // LOAD 折线临时关闭(P1-4),保留 LOAD_TOP/LOAD_H 作为状态带上方留白与 hover 游标高度。
  const loadPoints = "";
  const loadArea = "";

  function findSegmentAt(x: number): { seg: TimelineSegment; ts: number } | null {
    if (segments.length === 0 || total <= 0) return null;
    const tFrac = Math.max(0, Math.min(1, x / W));
    const targetSec = tFrac * total;
    let acc = 0;
    for (const seg of segments) {
      if (targetSec <= acc + seg.duration_sec) {
        return { seg, ts: start + targetSec };
      }
      acc += seg.duration_sec;
    }
    const last = segments[segments.length - 1];
    return { seg: last, ts: end };
  }

  function onMove(e: React.MouseEvent<SVGSVGElement>) {
    if (!svgRef.current) return;
    const rect = svgRef.current.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width) * W;
    setHoverX(Math.max(0, Math.min(W, x)));
  }

  function onLeave() {
    setHoverX(null);
  }

  const hoverInfo = hoverX != null ? findSegmentAt(hoverX) : null;

  if (segments.length === 0) {
    return (
      <div
        data-testid="timeline-empty"
        className="text-fg-muted text-sm py-4 bg-surface border border-border rounded-lg shadow-panel px-3"
      >
        暂无时间线数据
      </div>
    );
  }

  return (
    <div
      data-testid="state-timeline"
      className="relative bg-surface border border-border rounded-lg p-3 shadow-panel"
    >
      {/* 左上角窗口控件 */}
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

      <svg
        ref={svgRef}
        width="100%"
        height={H}
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="none"
        onMouseMove={onMove}
        onMouseLeave={onLeave}
        className="block"
        role="img"
        aria-label="state timeline"
      >
        {/* 0 轴 */}
        <line
          x1="0"
          y1={LOAD_TOP + LOAD_H}
          x2={W}
          y2={LOAD_TOP + LOAD_H}
          stroke="var(--border-strong)"
          strokeDasharray="2,3"
          strokeWidth="0.5"
        />

        {/* LOAD 区域填充 */}
        {loadArea && (
          <path d={loadArea} fill="var(--accent)" opacity="0.10" />
        )}
        {/* LOAD 折线 */}
        {loadPoints && (
          <polyline
            fill="none"
            stroke="var(--accent)"
            strokeWidth="1.5"
            strokeLinejoin="round"
            strokeLinecap="round"
            points={loadPoints}
          />
        )}

        {/* 状态带 */}
        {(() => {
          let acc = 0;
          return segments.map((seg, i) => {
            const x = (acc / total) * W;
            const w = (seg.duration_sec / total) * W;
            acc += seg.duration_sec;
            return (
              <rect
                key={i}
                data-testid={`timeline-seg-${i}`}
                data-state={seg.state}
                x={x}
                y={STATE_BAND_Y}
                width={w}
                height={STATE_BAND_H}
                fill={STATE_COLOR[seg.state]}
                opacity={seg.state === "FREE" ? 0.55 : 0.85}
              >
                <title>{`${seg.state} · ${formatDuration(seg.duration_sec)}`}</title>
              </rect>
            );
          });
        })()}

        {/* 会话 markers */}
        {total > 0 && sessions.map((s, i) => {
          const offset = s.login_ts - start;
          if (offset < 0 || offset > total) return null;
          const x = (offset / total) * W;
          return (
            <line
              key={i}
              x1={x}
              y1={LOAD_TOP}
              x2={x}
              y2={STATE_BAND_Y + STATE_BAND_H}
              stroke="var(--accent)"
              strokeWidth="1"
              opacity="0.6"
            />
          );
        })}

        {/* hover 游标 */}
        {hoverX != null && (
          <line
            data-testid="timeline-cursor"
            x1={hoverX}
            y1={0}
            x2={hoverX}
            y2={H - 8}
            stroke="var(--accent)"
            strokeWidth="1"
            opacity="0.85"
          />
        )}
      </svg>

      {/* tooltip */}
      {hoverInfo && hoverX != null && (() => {
        const pct = (hoverX / W) * 100;
        const flipLeft = pct > 70;
        return (
        <div
          data-testid="timeline-tooltip"
          className="pointer-events-none absolute top-2 z-10 px-2 py-1 rounded-sm
                     bg-bg border border-border-strong shadow-panel
                     font-mono text-[10px] uppercase tracking-[0.14em] text-fg whitespace-nowrap"
          style={
            flipLeft
              ? { right: `calc(${100 - pct}% + 8px)` }
              : { left: `calc(${pct}% + 8px)` }
          }
        >
          <div className="text-fg-subtle">
            {formatTs(hoverInfo.ts)}
          </div>
          <div className="flex items-center gap-1.5">
            <span
              className="inline-block w-1.5 h-1.5 rounded-full"
              style={{ background: STATE_COLOR[hoverInfo.seg.state] }}
              aria-hidden="true"
            />
            <span>{stateLabel(hoverInfo.seg.state)}</span>
            <span className="text-fg-muted normal-case tracking-normal">
              · {formatDuration(hoverInfo.seg.duration_sec)}
            </span>
          </div>
        </div>
        );
      })()}
    </div>
  );
}
