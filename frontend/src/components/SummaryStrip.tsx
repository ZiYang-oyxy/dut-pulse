import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { ApiError, getSummary } from "../lib/api";
import type { HostListItem, State } from "../types";
import { paramsFromSearch, searchFromParams } from "../lib/filters";
import { stateDot, stateLabel, STALE_INFO } from "../lib/states";
import { ErrorBanner } from "./ui/ErrorBanner";
import { StateLegend } from "./StateLegend";

const STATES: State[] = ["BUSY", "OCCUPIED", "IDLE_R", "FREE", "UNREACH", "AUTHFAIL"];

interface SummaryStripProps {
  hosts?: HostListItem[];
  compact?: boolean;
}

interface SparklineProps {
  values: number[]; // normalized 0..1
  width?: number;
  height?: number;
}

function Sparkline({ values, width = 240, height = 48 }: SparklineProps) {
  const safe = values.length > 0 ? values : [0, 0];
  const step = safe.length > 1 ? width / (safe.length - 1) : width;
  const pts = safe
    .map((v, i) => `${(i * step).toFixed(1)},${(height - v * height).toFixed(1)}`)
    .join(" ");
  const area = `M0,${height} L${pts} L${width},${height} Z`;
  return (
    <svg
      data-testid="summary-sparkline"
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className="shrink-0"
      aria-hidden="true"
    >
      <path d={area} fill="var(--accent-glow)" opacity="0.15" />
      <polyline
        fill="none"
        stroke="var(--accent)"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        points={pts}
      />
    </svg>
  );
}

// 把 24h heatmap (各 cell 是 State|"NONE") 转成 0..1 占用率
function heatmapToValues(heatmap: string[] | undefined): number[] {
  if (!heatmap || heatmap.length === 0) return [0, 0];
  return heatmap.map((s) => {
    if (s === "BUSY") return 1;
    if (s === "OCCUPIED") return 0.7;
    if (s === "IDLE_R") return 0.45;
    if (s === "FREE") return 0.15;
    return 0;
  });
}

export function SummaryStrip({ hosts, compact = false }: SummaryStripProps) {
  // only fetch when hosts not provided
  const q = useQuery({
    queryKey: ["summary"],
    queryFn: getSummary,
    refetchInterval: 30_000,
    enabled: hosts === undefined,
  });

  // derive counts/total/stale: from hosts if provided, else from q.data
  const derived = useMemo(() => {
    if (hosts) {
      const c = { BUSY: 0, OCCUPIED: 0, IDLE_R: 0, FREE: 0, UNREACH: 0, AUTHFAIL: 0, STALE: 0 };
      let staleCount = 0;
      for (const h of hosts) {
        c[h.state] = (c[h.state] ?? 0) + 1;
        if (h.stale) staleCount++;
      }
      c.STALE = staleCount;
      return { counts: c, total: hosts.length, heatmap: undefined };
    }
    const d = q.data;
    return {
      counts: d?.counts,
      total: d?.total ?? 0,
      heatmap: (d as unknown as { heatmap_24h?: string[] } | undefined)?.heatmap_24h,
    };
  }, [hosts, q.data]);

  const [sp, setSp] = useSearchParams();
  const loc = useLocation();
  const navigate = useNavigate();
  const cur = paramsFromSearch(sp);
  const onDashboard = loc.pathname === "/";

  if (hosts === undefined && q.isError) {
    const m =
      q.error instanceof ApiError
        ? `summary api ${q.error.status}`
        : (q.error as Error).message;
    return <ErrorBanner message={m} />;
  }

  const { counts: c, total, heatmap } = derived;
  const values = heatmapToValues(heatmap);
  // 仅当 24h heatmap 存在 ≥1 个非零桶时才渲染 sparkline。否则会得到一条贴底直线
  // (P1-7:右上角孤立白线),既无信息又像残留。
  const hasSparklineData = (heatmap?.length ?? 0) > 0 && values.some((v) => v > 0);

  function toggleState(s: State) {
    if (!onDashboard) {
      navigate(`/?state=${s}`);
      return;
    }
    const prev = cur.state ?? [];
    const next = prev.includes(s) ? prev.filter((x) => x !== s) : [...prev, s];
    setSp(searchFromParams({ ...cur, state: next }), { replace: true });
  }

  function chipCls(active: boolean) {
    return [
      "inline-flex items-center gap-1.5 px-2 py-1 rounded-sm",
      "font-mono text-[10px] font-bold leading-none uppercase tracking-[0.14em]",
      "transition-colors",
      "cursor-pointer",
      active
        ? "bg-[rgba(0,224,164,.14)] border border-accent text-fg"
        : "bg-surface-2 border border-border text-fg-muted hover:text-fg hover:border-border-strong",
    ].join(" ");
  }

  // chip 只渲染计数 != 0 的项;STALE 同样
  const visibleStates = STATES.filter((s) => (c?.[s] ?? 0) !== 0);
  const showStale = (c?.STALE ?? 0) !== 0;

  // Container classes: compact removes border/bg/shadow and shrinks padding
  const containerCls = compact
    ? "flex flex-wrap items-center gap-3 sm:gap-4 p-2"
    : "flex flex-wrap items-center gap-3 sm:gap-4 p-3 sm:p-4 bg-surface border border-border rounded-lg shadow-panel";

  // Total number font size: compact = 24px, normal = 36px
  const totalNumCls = compact
    ? "font-mono text-[24px] leading-none font-semibold text-fg osc-glow tabular-nums"
    : "font-mono text-[36px] leading-none font-semibold text-fg osc-glow tabular-nums";

  // "hosts" suffix font size: compact = 11px, normal = 14px
  const totalSuffixCls = compact
    ? "text-fg-muted text-[11px] ml-2 font-normal"
    : "text-fg-muted text-[14px] ml-2 font-normal";

  return (
    <div
      data-testid="summary-strip"
      className={containerCls}
    >
      <div className="flex flex-col gap-0.5 shrink-0">
        <div
          data-testid="summary-total"
          className={totalNumCls}
        >
          <span>{total}</span>
          <span className={totalSuffixCls}>hosts</span>
        </div>
        {!compact && (
          <div className="flex items-center gap-1.5 text-[11px] uppercase tracking-[0.18em] text-fg-subtle font-mono">
            <span
              className="inline-block w-1.5 h-1.5 rounded-full bg-accent"
              style={{ animation: "pulse-soft 1.6s ease-in-out infinite" }}
              aria-hidden="true"
            />
            <span>live · summary</span>
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        {visibleStates.map((s) => {
          const active = onDashboard && (cur.state ?? []).includes(s);
          return (
            <button
              key={s}
              type="button"
              data-testid={`summary-${s}`}
              data-active={active ? "true" : "false"}
              onClick={() => toggleState(s)}
              aria-pressed={active}
              aria-label={`${stateLabel(s)} ${c?.[s] ?? "—"}`}
              className={chipCls(active)}
            >
              <span className={`w-1.5 h-1.5 rounded-full ${stateDot(s)}`} />
              <span className="hidden md:inline">{stateLabel(s)}</span>
              <span className="text-fg tabular-nums ml-0.5">{c?.[s] ?? "—"}</span>
            </button>
          );
        })}
        {showStale && (
          <span
            data-testid="summary-STALE"
            className="hidden md:inline-flex items-center gap-1.5 px-2 py-1 rounded-sm
                       font-mono text-[10px] font-bold leading-none uppercase tracking-[0.14em]
                       border border-dashed border-state-stale text-fg-muted"
          >
            <span>{STALE_INFO.label}</span>
            <span className="text-fg tabular-nums">{c?.STALE ?? "—"}</span>
          </span>
        )}
        <div className="hidden lg:inline-flex">
          <StateLegend />
        </div>
      </div>

      {hasSparklineData && (
        <div className="hidden xl:block ml-auto">
          <Sparkline values={values} />
        </div>
      )}
    </div>
  );
}
