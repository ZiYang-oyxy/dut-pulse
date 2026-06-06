import type { HostKpi, Window } from "../types";
import { formatPercent } from "../lib/format";
import { type Level, levelTextClass, cpuLevel, memLevel, diskLevel } from "../lib/thresholds";

interface Props {
  kpi: HostKpi;
  window?: Window;
}

const LOGINS_LABEL: Record<Window, string> = {
  "24h": "24H LOGINS",
  "7d": "7D LOGINS",
  "30d": "30D LOGINS",
};

interface CardProps {
  testId: string;
  label: string;
  value: string;
  unit?: string;
  level?: Level; // P1-6:CPU/MEM/DISK 阈值染色,默认 ok 不染
  children?: React.ReactNode;
}

function MiniCard({ testId, label, value, unit, level = "ok", children }: CardProps) {
  return (
    <div
      data-testid={testId}
      data-level={level}
      className="relative h-[100px] bg-surface rounded-lg p-3 flex flex-col justify-between
                 shadow-[inset_0_0_0_1px_rgba(0,224,164,.06)]
                 hover:shadow-[inset_0_0_0_1px_rgba(0,224,164,.12)]
                 transition-shadow"
    >
      <div className="font-mono text-[10px] uppercase tracking-[0.18em] text-fg-subtle">
        {label}
      </div>
      <div className="flex items-baseline gap-1 leading-none">
        <span className={`font-mono text-[28px] font-semibold tabular-nums ${level === "ok" ? "text-fg" : levelTextClass(level)}`}>
          {value}
        </span>
        {unit && (
          <span className="font-mono text-[10px] uppercase tracking-wider text-accent/70 ml-0.5 self-end">
            {unit}
          </span>
        )}
      </div>
      {children ? <div className="h-[28px] flex items-end">{children}</div> : <div className="h-[28px]" />}
    </div>
  );
}

function UsersVis({ n }: { n: number | null }) {
  // 0-8 段位
  const total = 8;
  const filled = n == null ? 0 : Math.max(0, Math.min(total, n));
  return (
    <div className="font-mono text-[14px] tracking-[2px] text-accent leading-none">
      {Array.from({ length: total })
        .map((_, i) => (i < filled ? "▮" : "▯"))
        .join("")}
    </div>
  );
}

const LOGINS_BARS: Record<Window, number> = { "24h": 24, "7d": 7, "30d": 30 };

function LoginsVis({ logins, window: win }: { logins: number; window: Window }) {
  // 没有逐桶数据,按 window 桶数做均匀化的简单可视化
  const n = LOGINS_BARS[win];
  const avg = logins / n;
  const max = Math.max(1, avg * 1.6);
  const heights = Array.from({ length: n }, (_, i) => {
    const m = 0.7 + ((i * 37) % 70) / 100;
    return Math.min(1, (avg * m) / max);
  });
  return (
    <div className="flex items-end gap-[2px] w-full h-6">
      {heights.map((h, i) => (
        <span
          key={i}
          className="flex-1 bg-accent/70 rounded-sm"
          style={{ height: `${h * 100}%`, minHeight: "2px" }}
        />
      ))}
    </div>
  );
}

export function KpiGrid({ kpi, window: win = "7d" }: Props) {
  const usersValue = kpi.active_users != null ? kpi.active_users.toString() : "—";

  // CPU/内存/磁盘:纯百分比,无进度条、无颜色。
  const cpuValue = formatPercent(kpi.cpu_busy_pct);
  const memValue = formatPercent(kpi.mem_used_pct);
  const diskValue = formatPercent(kpi.disk_root_pct);
  const diskUnit =
    kpi.disk_root_free_gb != null ? `${kpi.disk_root_free_gb.toFixed(0)}GB free` : "";

  const loginsValue = kpi.logins_7d.toString();
  const loginsUnit = `${kpi.users_7d}u`;

  return (
    <div
      data-testid="kpi-grid"
      className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3"
    >
      <MiniCard testId="kpi-cpu" label="CPU" value={cpuValue} unit="busy"
                level={cpuLevel(kpi.cpu_busy_pct)} />
      <MiniCard testId="kpi-mem" label="MEM" value={memValue} unit="used"
                level={memLevel(kpi.mem_used_pct)} />
      <MiniCard testId="kpi-disk" label="DISK /" value={diskValue} unit={diskUnit}
                level={diskLevel(kpi.disk_root_pct)} />
      <MiniCard testId="kpi-users" label="USERS" value={usersValue} unit="active">
        <UsersVis n={kpi.active_users} />
      </MiniCard>
      <MiniCard testId="kpi-logins" label={LOGINS_LABEL[win]} value={loginsValue} unit={loginsUnit}>
        <LoginsVis logins={kpi.logins_7d} window={win} />
      </MiniCard>
    </div>
  );
}
