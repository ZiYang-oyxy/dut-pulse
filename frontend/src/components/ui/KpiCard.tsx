interface Props {
  label: string;
  value: string;
  hint?: string;
  accent?: "default" | "warn" | "danger";
}

const ACCENT: Record<NonNullable<Props["accent"]>, string> = {
  default: "text-fg",
  warn: "text-state-idle",
  danger: "text-state-busy",
};

export function KpiCard({ label, value, hint, accent = "default" }: Props) {
  return (
    <div
      data-testid="kpi-card"
      data-accent={accent}
      className="rounded-lg p-3 bg-gradient-to-b from-surface to-[#0c1224]
                 border border-border shadow-card flex flex-col gap-0.5"
    >
      <div className="text-[11px] uppercase tracking-wider text-fg-muted">{label}</div>
      <div
        className={`text-[24px] font-semibold leading-tight tabular-nums tracking-[-0.01em] ${ACCENT[accent]}`}
      >
        {value}
      </div>
      {hint && <div className="text-[11px] text-fg-muted">{hint}</div>}
    </div>
  );
}
