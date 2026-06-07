import type { InsightsTopUser } from "../types";

interface Props {
  users?: InsightsTopUser[];
  loading?: boolean;
}

function fmtDuration(sec: number): string {
  if (sec <= 0) return "—";
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  if (h >= 24) {
    const d = Math.floor(h / 24);
    const rh = h % 24;
    return rh > 0 ? `${d}d ${rh}h` : `${d}d`;
  }
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

export function TopUsersList({ users, loading }: Props) {
  const list = users ?? [];
  const maxSec = Math.max(1, ...list.map((u) => u.session_sec));

  return (
    <section
      data-testid="top-users-list"
      className="bg-surface border border-border rounded-md p-3 sm:p-4"
    >
      <div className="flex items-baseline justify-between mb-2 sm:mb-3">
        <h3 className="text-sm font-semibold">Top 重度使用者</h3>
        <span className="text-[11px] text-fg-muted">
          {loading ? "加载中…" : "按窗口内累计 session 时长"}
        </span>
      </div>
      {!loading && list.length === 0 ? (
        <div className="text-fg-muted text-sm py-6 text-center">窗口内没有 session 记录</div>
      ) : (
        <div className="grid gap-y-1.5 gap-x-3 text-sm" style={{ gridTemplateColumns: "auto 1fr auto auto" }}>
          {list.map((u, i) => (
            <div key={u.user} className="contents" data-testid={`top-user-${u.user}`}>
              <span className="text-fg-muted tabular-nums text-right">{i + 1}</span>
              <div className="relative h-[18px] bg-surface-2 rounded-sm overflow-hidden">
                <div
                  className="absolute inset-y-0 left-0 bg-gradient-to-r from-state-busy/70 to-state-busy/30"
                  style={{ width: `${(u.session_sec / maxSec) * 100}%` }}
                />
                <span className="relative px-2 leading-[18px] font-medium">{u.user}</span>
              </div>
              <span className="text-fg tabular-nums text-right">
                {fmtDuration(u.session_sec)}
              </span>
              <span className="text-fg-muted text-[11px] self-center">
                {u.host_count} 台
              </span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
