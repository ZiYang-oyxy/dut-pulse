import { useMemo, useState } from "react";
import type { SessionItem } from "../types";
import { formatDuration, formatTs } from "../lib/format";

interface Props {
  sessions: SessionItem[];
}

interface Group {
  key: string; // 联合分组键 user|ip,稳定且可作 React key 与 testid
  user: string;
  ip: string;
  rows: SessionItem[];
}

// 按 (user, from_ip) 联合分组:同 IP 下若有多用户(常见于跳板机),不再被折叠成
// 仅显示首个用户的单行,避免「看不到 bob/alice/dave」(P1-5)。
function groupByUserIp(sessions: SessionItem[]): Group[] {
  const out: Group[] = [];
  const seen = new Map<string, Group>();
  for (const s of sessions) {
    const ip = s.from_ip ?? "—";
    const user = s.user;
    const key = `${user}|${ip}`;
    let g = seen.get(key);
    if (!g) {
      g = { key, user, ip, rows: [] };
      seen.set(key, g);
      out.push(g);
    }
    g.rows.push(s);
  }
  return out;
}

function durationBg(sec: number): { color: string; threshold: "ok" | "warn" | "danger" } {
  if (sec >= 8 * 3600) return { color: "bg-state-busy", threshold: "danger" };
  if (sec >= 4 * 3600) return { color: "bg-state-occupied", threshold: "warn" };
  return { color: "bg-state-free/70", threshold: "ok" };
}

function DurationCell({ sec, idx }: { sec: number; idx: number }) {
  const { color, threshold } = durationBg(sec);
  // 最长 24h 归一化
  const ratio = Math.max(0, Math.min(1, sec / (24 * 3600)));
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <span className="font-mono tabular-nums">{formatDuration(sec)}</span>
      <span
        data-testid={`session-duration-bar-${idx}`}
        data-threshold={threshold}
        className="inline-block w-12 h-1.5 bg-border/60 rounded-sm overflow-hidden"
      >
        <span
          className={`block h-full ${color}`}
          style={{ width: `${(ratio * 100).toFixed(1)}%` }}
        />
      </span>
    </span>
  );
}

interface RowProps {
  s: SessionItem;
  globalIdx: number;
}

function SessionRow({ s, globalIdx }: RowProps) {
  return (
    <tr
      data-testid={`session-row-${globalIdx}`}
      data-alive={s.alive ? "true" : "false"}
      className="odd:bg-transparent even:bg-[var(--row-stripe)] hover:bg-[var(--row-hover)] transition-colors"
    >
      <td className="px-3 py-2 font-mono">{s.user}</td>
      <td className="px-3 py-2 font-mono text-fg-muted">{s.from_ip ?? "—"}</td>
      <td className="px-3 py-2 font-mono text-fg-muted">{formatTs(s.login_ts)}</td>
      <td className="px-3 py-2">
        <DurationCell sec={s.duration_sec} idx={globalIdx} />
      </td>
      <td className="px-3 py-2">
        {s.alive ? (
          <span className="inline-flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-[0.14em] text-accent">
            <span
              className="w-1.5 h-1.5 rounded-full bg-accent"
              style={{ animation: "pulse-soft 1.6s ease-in-out infinite", boxShadow: "0 0 6px var(--accent)" }}
              aria-hidden="true"
            />
            live
          </span>
        ) : (
          <span className="font-mono text-[11px] uppercase tracking-[0.14em] text-fg-subtle">
            ─ closed
          </span>
        )}
      </td>
    </tr>
  );
}

export function SessionTable({ sessions }: Props) {
  const groups = useMemo(() => groupByUserIp(sessions), [sessions]);
  // 默认展开任何含 LIVE 会话的折叠组,避免活跃 ssh 连接被默认隐藏
  const defaultExpanded = useMemo(
    () => new Set(groups.filter((g) => g.rows.length > 1 && g.rows.some((r) => r.alive)).map((g) => g.key)),
    [groups],
  );
  const [expanded, setExpanded] = useState<Set<string>>(defaultExpanded);

  function toggle(key: string) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  return (
    <div
      data-testid="session-table"
      className="bg-surface border border-border rounded-lg overflow-hidden shadow-panel"
    >
      <div className="px-3 py-2 font-mono text-[10px] uppercase tracking-[0.18em] text-fg-subtle bg-surface-2">
        最近会话
      </div>
      {sessions.length === 0 ? (
        <div className="px-3 py-4 text-fg-muted text-sm">暂无登录记录</div>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="[&>th]:bg-surface-2 [&>th]:sticky [&>th]:top-[56px] [&>th]:z-[1]">
              <th className="px-3 py-2 text-left font-mono text-[10px] uppercase tracking-[0.18em] text-fg-subtle font-semibold">用户</th>
              <th className="px-3 py-2 text-left font-mono text-[10px] uppercase tracking-[0.18em] text-fg-subtle font-semibold">来源</th>
              <th className="px-3 py-2 text-left font-mono text-[10px] uppercase tracking-[0.18em] text-fg-subtle font-semibold">登录时间</th>
              <th className="px-3 py-2 text-left font-mono text-[10px] uppercase tracking-[0.18em] text-fg-subtle font-semibold">时长</th>
              <th className="px-3 py-2 text-left font-mono text-[10px] uppercase tracking-[0.18em] text-fg-subtle font-semibold">状态</th>
            </tr>
          </thead>
          <tbody>
            {(() => {
              const out: React.ReactNode[] = [];
              let idx = 0;
              for (const g of groups) {
                if (g.rows.length === 1) {
                  out.push(<SessionRow key={`${g.key}-${idx}`} s={g.rows[0]} globalIdx={idx} />);
                  idx += 1;
                  continue;
                }
                const isOpen = expanded.has(g.key);
                // 折叠行用第一条作为代表
                const head = g.rows[0];
                const headIdx = idx;
                const aliveCount = g.rows.filter((row) => row.alive).length;
                out.push(
                  <tr
                    key={`fold-${g.key}`}
                    data-testid={`session-fold-${g.key}`}
                    data-expanded={isOpen ? "true" : "false"}
                    onClick={() => toggle(g.key)}
                    className="cursor-pointer odd:bg-transparent even:bg-[var(--row-stripe)] hover:bg-[var(--row-hover)] transition-colors"
                  >
                    <td className="px-3 py-2 font-mono">{head.user}</td>
                    <td className="px-3 py-2 font-mono text-fg-muted">
                      <span>{g.ip}</span>{" "}
                      <span className="text-accent">{isOpen ? "▴" : "▾"}</span>{" "}
                      <span className="text-fg-subtle">×{g.rows.length}</span>
                    </td>
                    <td className="px-3 py-2 font-mono text-fg-muted">{formatTs(head.login_ts)}</td>
                    <td className="px-3 py-2">
                      <DurationCell sec={head.duration_sec} idx={headIdx} />
                    </td>
                    <td className="px-3 py-2">
                      {aliveCount > 0 ? (
                        <span className="inline-flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-[0.14em] text-accent">
                          <span
                            className="w-1.5 h-1.5 rounded-full bg-accent"
                            style={{ animation: "pulse-soft 1.6s ease-in-out infinite", boxShadow: "0 0 6px var(--accent)" }}
                            aria-hidden="true"
                          />
                          {aliveCount === 1 ? "live" : `live ×${aliveCount}`}
                        </span>
                      ) : (
                        <span className="font-mono text-[11px] uppercase tracking-[0.14em] text-fg-subtle">
                          ─ closed
                        </span>
                      )}
                    </td>
                  </tr>,
                );
                idx += 1;
                if (isOpen) {
                  for (let j = 1; j < g.rows.length; j++) {
                    out.push(<SessionRow key={`${g.key}-${idx}`} s={g.rows[j]} globalIdx={idx} />);
                    idx += 1;
                  }
                } else {
                  // 仍消费索引,保持后续 testid 与 sessions 序一致
                  idx += g.rows.length - 1;
                }
              }
              return out;
            })()}
          </tbody>
        </table>
      )}
    </div>
  );
}
