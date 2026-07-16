import type { State, HostOverlay } from "../../types";
import { stateLabel } from "../../lib/states";
import { CalendarClock } from "lucide-react";
import { Icon } from "./Icon";

interface Props {
  state: State;
  stale?: boolean;
  overlay?: HostOverlay;
}

const STATE_COLOR: Record<State, string> = {
  BUSY: "var(--state-busy)",
  OCCUPIED: "var(--state-occupied)",
  IDLE_R: "var(--state-idle)",
  FREE: "var(--state-free)",
  UNREACH: "var(--state-unreach)",
  AUTHFAIL: "var(--state-authfail)",
};

const FG: Record<State, string> = {
  BUSY: "text-state-busy",
  OCCUPIED: "text-state-occupied",
  IDLE_R: "text-state-idle",
  FREE: "text-state-free",
  UNREACH: "text-fg-muted",
  AUTHFAIL: "text-state-authfail",
};

function overlayTitle(o: HostOverlay): string {
  const parts = [o.marker_label, o.marker_tooltip].filter(
    (s): s is string => s != null && s !== "",
  );
  return parts.length > 0 ? parts.join(" · ") : "已预约";
}

export function StateBadge({ state, stale = false, overlay }: Props) {
  const color = STATE_COLOR[state];
  const glow = state === "BUSY" || state === "OCCUPIED";
  const dashed = stale || state === "UNREACH" ? "!border-dashed" : "";
  const containerStyle: React.CSSProperties = {
    borderColor: state === "UNREACH" ? "var(--state-stale)" : `${color}55`,
    backgroundColor: state === "UNREACH" ? "transparent" : `${color}1f`,
    boxShadow: glow ? `0 0 14px ${color}2e` : undefined,
  };
  const dotStyle: React.CSSProperties = {
    backgroundColor: color,
    boxShadow: glow ? `0 0 6px ${color}` : undefined,
    animation: glow ? "pulse-soft 1.6s ease-in-out infinite" : undefined,
  };

  return (
    <span
      data-testid="state-badge"
      data-state={state}
      data-stale={stale ? "true" : "false"}
      style={containerStyle}
      className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-sm border
                  font-mono text-[10px] font-bold tracking-[0.04em] leading-none
                  whitespace-nowrap
                  ${FG[state]} ${dashed}`}
    >
      <span
        className="w-1.5 h-1.5 shrink-0 rounded-full"
        style={dotStyle}
      />
      <span className="shrink-0 whitespace-nowrap">{stateLabel(state)}</span>
      {overlay?.marker && (
        <span
          data-testid="overlay-marker"
          role="img"
          aria-label={overlayTitle(overlay)}
          title={overlayTitle(overlay)}
          className="ml-1 inline-flex shrink-0 items-center gap-0.5 rounded-sm border border-accent/50
                     bg-accent/15 px-1 py-px text-[8px] font-semibold tracking-normal text-accent
                     whitespace-nowrap cursor-help"
        >
          <Icon as={CalendarClock} size={9} aria-hidden="true" />
          预约
        </span>
      )}
      {stale && <span className="ml-1 shrink-0 whitespace-nowrap text-fg-subtle text-[9px]">·沉寂</span>}
    </span>
  );
}
