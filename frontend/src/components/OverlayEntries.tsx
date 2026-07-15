import type { HostOverlay } from "../types";
import { formatTsShort } from "../lib/format";

interface Props {
  overlay?: HostOverlay;
}

function fmtRange(startTs: number, endTs: number): string {
  return `${formatTsShort(startTs)} – ${formatTsShort(endTs)}`;
}

/** 通用 overlay 条目区块(无业务语义):有条目才渲染,顺序由后端决定。 */
export function OverlayEntries({ overlay }: Props) {
  const entries = overlay?.entries ?? [];
  if (entries.length === 0) return null;
  return (
    <section
      data-testid="overlay-entries"
      aria-label="overlay 条目"
      className="rounded-lg border border-border bg-surface p-3 shadow-panel"
    >
      <ul className="flex flex-col gap-1.5">
        {entries.map((e, i) => (
          <li
            key={`${e.start_ts}-${i}`}
            data-testid="overlay-entry"
            className="flex items-baseline gap-2 font-mono text-sm"
          >
            <span className="text-fg font-semibold">{e.label}</span>
            <span className="text-fg-muted">{e.detail}</span>
            <span className="text-fg-subtle text-[11px] ml-auto tabular-nums">
              {fmtRange(e.start_ts, e.end_ts)}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
