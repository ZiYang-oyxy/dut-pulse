import { useNavigate } from "react-router-dom";
import { memo, useMemo, useState, useRef, useSyncExternalStore, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import { Pencil, CalendarClock } from "lucide-react";
import type { HostListItem, State, Window } from "../types";
import { formatDuration, formatPct } from "../lib/format";
import { vacancyColor, stateLabel, stateDot } from "../lib/states";
import { formatBucketRange } from "../lib/bucketTime";
import { bucketReservations } from "../lib/bucketReservation";
import { useClampedAnchor } from "../lib/useClampedAnchor";
import { getHostTagsSnapshot, subscribe } from "../lib/localStore";
import { TagEditor } from "./TagEditor";
import { Icon } from "./ui/Icon";
import { Heatbar } from "./ui/Heatbar";
import { FreqBar } from "./ui/FreqBar";
import { StateBadge } from "./ui/StateBadge";
import { EnergyBars } from "./ui/EnergyBars";
import { CellTooltip, useCellTooltip } from "./ui/CellTooltip";

interface Props {
  host: HostListItem;
  window: Window;
  /** 列表全局归一化分母,见 HostTable 计算说明。0 时 FreqBar 退化为自归一。 */
  loginMax?: number;
  rebootMax?: number;
}

const STATE_VAR: Record<State, string> = {
  BUSY: "var(--state-busy)",
  OCCUPIED: "var(--state-occupied)",
  IDLE_R: "var(--state-idle)",
  FREE: "var(--state-free)",
  UNREACH: "var(--state-unreach)",
  AUTHFAIL: "var(--state-authfail)",
};

// 活跃状态桶 → 状态色点 class（NONE 无点）
function bucketDot(bucket: string): string | null {
  if (bucket === "NONE") return null;
  return stateDot(bucket as State);
}

// 活跃状态桶 → 中文名（NONE 显示无数据）
function bucketStateName(bucket: string): string {
  if (bucket === "NONE") return "无数据";
  return stateLabel(bucket as State);
}

function CategoryChip({ value }: { value: string | null }) {
  if (!value) return <span className="text-fg-subtle">—</span>;
  return (
    <span
      data-testid="cell-category"
      className="inline-block px-1.5 py-0.5 rounded-sm font-mono text-[11px]
                 bg-surface-2 text-fg-muted"
    >
      {value}
    </span>
  );
}

function GroupChip({ value }: { value: string | null }) {
  if (!value) return <span className="text-fg-subtle">—</span>;
  return (
    <span
      data-testid="cell-group"
      className="inline-block px-1.5 py-0.5 rounded-sm font-mono text-[11px]
                 bg-[rgba(108,155,210,.12)] border border-[rgba(108,155,210,.35)] text-[#A8C4E8]"
    >
      {value}
    </span>
  );
}

const TAG_DISPLAY_LIMIT = 3;

function TagsCell({ tags }: { tags: string[] }) {
  const [anchor, setAnchor] = useState<DOMRect | null>(null);
  const ref = useRef<HTMLSpanElement>(null);
  const { ref: popRef, style } = useClampedAnchor<HTMLSpanElement>(anchor, {
    side: "bottom",
    align: "start",
  });
  if (tags.length === 0) return <span className="text-fg-subtle">—</span>;
  const head = tags.slice(0, TAG_DISPLAY_LIMIT);
  const overflow = tags.length - head.length;
  return (
    <span ref={ref} data-testid="cell-tags" className="inline-flex flex-wrap items-center gap-1">
      {head.map((t) => (
        <span
          key={t}
          className="font-mono text-[10px] px-1 py-px rounded-sm
                     bg-[rgba(224,184,112,.10)] border border-[rgba(224,184,112,.35)] text-[#E0B870]"
        >
          <span className="text-accent">#</span>
          {t}
        </span>
      ))}
      {overflow > 0 && (
        <span
          data-testid="cell-tags-more"
          tabIndex={0}
          aria-label={`还有 ${overflow} 个标签`}
          onMouseEnter={(e) =>
            setAnchor((e.target as HTMLElement).getBoundingClientRect())
          }
          onMouseLeave={() => setAnchor(null)}
          onFocus={(e) =>
            setAnchor((e.target as HTMLElement).getBoundingClientRect())
          }
          onBlur={() => setAnchor(null)}
          className="font-mono text-[10px] text-fg-subtle cursor-help outline-none
                     focus-visible:ring-1 focus-visible:ring-accent/50 rounded-sm px-0.5"
        >
          +{overflow}
        </span>
      )}
      {anchor &&
        createPortal(
          <span
            ref={popRef}
            role="tooltip"
            style={{ ...style, maxWidth: "min(240px, calc(100vw - 16px))" }}
            className="z-[100] rounded-md border border-border bg-surface-2 px-2 py-1
                       text-[11px] font-mono text-fg shadow-panel break-words pointer-events-none"
          >
            {tags.join(" · ")}
          </span>,
          document.body,
        )}
    </span>
  );
}

function LocalTagsCell({ hostId }: { hostId: number }) {
  const [editing, setEditing] = useState(false);
  const hostTags = useSyncExternalStore(subscribe, getHostTagsSnapshot, getHostTagsSnapshot);
  const tags = hostTags[hostId] ?? [];
  const hasTags = tags.length > 0;

  return (
    <span className="relative inline-flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
      <TagsCell tags={tags} />
      <button
        type="button"
        data-testid={`tag-edit-${hostId}`}
        aria-label="编辑标签"
        onClick={(e) => {
          e.stopPropagation();
          setEditing(true);
        }}
        className={[
          "inline-flex h-5 w-5 items-center justify-center rounded text-fg-subtle",
          "transition-opacity",
          hasTags ? "opacity-20" : "opacity-0",
          "group-hover/row:opacity-100 group-focus-within/row:opacity-100",
          "hover:bg-surface-2 hover:text-fg",
          "focus:opacity-100 focus:outline-none focus-visible:ring-1 focus-visible:ring-accent/50",
        ].join(" ")}
      >
        <Icon as={Pencil} size={12} />
      </button>
      {editing && (
        <span
          data-testid="tag-editor"
          onMouseDown={(e) => e.stopPropagation()}
          onClick={(e) => e.stopPropagation()}
          onKeyDown={(e) => e.stopPropagation()}
          className="absolute left-0 top-full z-[90] mt-1"
        >
          <TagEditor hostId={hostId} onClose={() => setEditing(false)} />
        </span>
      )}
    </span>
  );
}

// React.memo：30s 轮询 / 过滤切换 / 别的行 hover 触发 HostTable 重渲时，
// props 浅比较短路 —— host 引用未变(react-query 数据稳定)的行不再 reconcile，
// 整棵子树(StateBadge/EnergyBars/Heatbar/FreqBar/Chip…)随之跳过。
// 行自身 hover 改的是内部 useCellTooltip state，仍会(也只会)重渲当前行。
export const HostRow = memo(function HostRow({ host, window: win, loginMax, rebootMax }: Props) {
  const nav = useNavigate();
  const { tip, show, hide } = useCellTooltip();
  const c = host.current;

  // 预约叠加:把 overlay.entries 映射到活跃热力条的桶索引。
  // reservedIdx 决定哪些桶叠紫点;resvByBucket 供 hover 时取该桶预约人。
  // now 取一次并共享给 formatBucketRange,保证点位与桶时间轴同一基准。
  const now = Date.now();
  const resvByBucket = useMemo(
    () => bucketReservations(host.overlay?.entries ?? [], win, host.heatmap.length, now),
    [host.overlay, win, host.heatmap.length, now],
  );
  const reservedIdx = useMemo(() => new Set(resvByBucket.keys()), [resvByBucket]);

  // 「活跃来源」列:当前正被预约(marker=true)时,覆盖成预约人 + 日历 icon;
  // 否则维持原样显示当前登录用户 `user@ip ×N`。
  const marked = host.overlay?.marker === true;
  const reserveLabel = host.overlay?.marker_label ?? null;
  const reserveTooltip = host.overlay?.marker_tooltip ?? null;

  // 「活跃来源」列(P2-11):top_user 是当前最活跃用户,top_user_from 是其来源 IP,
  // active_users 是当前活跃用户总数。展示格式 `user@ip ×N`,N 仅在 ≥2 时显示,避免
  // active_users=1 时多余的 ×1。无 top_user 时回退到 `—`(覆盖 UNREACH / 空闲场景)。
  const userCell = c.top_user
    ? `${c.top_user}${c.top_user_from ? "@" + c.top_user_from : ""}` +
      (c.active_users != null && c.active_users >= 2 ? ` ×${c.active_users}` : "")
    : "—";
  const ipCell = host.ssh_target.includes("@")
    ? host.ssh_target.split("@", 2)[1]
    : host.ssh_target;
  const fade = host.state === "UNREACH" || host.stale;

  function open() {
    nav(`/hosts/${host.id}`);
  }

  const rowStyle: CSSProperties & Record<"--state-color", string> = {
    "--state-color": STATE_VAR[host.state],
  };

  return (
    <tr
      data-testid={`host-row-${host.id}`}
      tabIndex={0}
      onClick={open}
      onKeyDown={(e) => {
        if (e.key === "Enter") open();
      }}
      style={rowStyle}
      className="cursor-pointer outline-none group/row
                 odd:bg-transparent even:bg-[var(--row-stripe)]
                 hover:!bg-[var(--row-hover)]
                 focus-visible:ring-1 focus-visible:ring-accent/40 focus-visible:ring-inset
                 transition-colors"
    >
      <td
        className="relative px-3 py-1.5 font-mono text-sm
                   before:absolute before:left-0 before:top-1.5 before:bottom-1.5 before:w-[2px]
                   before:bg-[var(--state-color)] before:rounded-full
                   group-hover/row:before:w-[3px]
                   group-hover/row:before:shadow-[0_0_10px_var(--state-color)]
                   group-hover/row:before:transition-all"
      >
        {host.hostname}
      </td>
      <td className="px-3 py-1.5 font-mono text-sm text-fg-muted">{ipCell}</td>
      <td className="px-3 py-1.5"><StateBadge state={host.state} stale={host.stale} overlay={host.overlay} /></td>
      <td className="px-3 py-1.5 text-sm text-right tabular-nums">{formatDuration(c.min_idle_sec)}</td>
      <td className="px-3 py-1.5 text-sm text-fg-muted">
        {marked ? (
          <span
            data-testid={`reserve-user-${host.id}`}
            title={reserveTooltip ?? undefined}
            className="inline-flex items-center gap-1 text-[#A9B4FF] cursor-help"
          >
            <Icon as={CalendarClock} size={12} aria-hidden="true" />
            <span className="font-mono">{reserveLabel ?? "已预约"}</span>
          </span>
        ) : (
          userCell
        )}
      </td>
      <td className="px-3 py-1.5"><CategoryChip value={host.category} /></td>
      <td className="px-3 py-1.5"><GroupChip value={host.group} /></td>
      <td className="px-3 py-1.5"><LocalTagsCell hostId={host.id} /></td>
      <td className="px-3 py-1.5">
        <EnergyBars
          cpu={c.cpu_busy_pct}
          mem={c.mem_used_pct}
          disk={c.disk_root_pct}
          testId={`res-${host.id}`}
        />
      </td>
      <td className="px-3 py-1.5 text-sm text-right tabular-nums font-semibold">
        {host.vacancy_rate != null ? (
          <span
            data-testid={`vacancy-${host.id}`}
            data-vacancy={host.vacancy_rate.toFixed(3)}
            style={{ color: vacancyColor(host.vacancy_rate) }}
          >
            {formatPct(host.vacancy_rate)}
          </span>
        ) : (
          <span data-testid={`vacancy-${host.id}`} className="text-fg-subtle">
            —
          </span>
        )}
      </td>
      <td className="px-3 py-1.5 w-64">
        <div className={fade ? "opacity-40" : ""}>
          <FreqBar
            testId={`freqbar-reboot-${host.id}`}
            counts={host.reboot_heatmap ?? []}
            variant="reboot"
            globalMax={rebootMax}
            className="mb-[3px]"
            onCellEnter={(rect, idx, count) =>
              show(
                rect,
                <span className="flex flex-col gap-0.5">
                  <span className="text-fg-muted">
                    {formatBucketRange(win, (host.reboot_heatmap ?? []).length, idx)}
                  </span>
                  <span className="flex items-center gap-1.5">
                    <span className="text-fg-subtle">重启</span>
                    <span className="text-fg">{count} 次</span>
                  </span>
                </span>,
              )
            }
            onCellLeave={hide}
          />
          <Heatbar
            testId={`heatbar-${host.id}`}
            buckets={host.heatmap}
            reservedIdx={reservedIdx}
            onCellEnter={(rect, idx, state, dist) => {
              // 多状态桶:按 count 降序展开 top-4,主行同时改为 "{dom} N 次 / 共 M"
              // 让用户先看见代表色占比;单状态桶维持旧行为(只显示状态名)。
              const distEntries = dist
                ? (Object.entries(dist) as [State, number][])
                    .filter(([, n]) => n > 0)
                    .sort((a, b) => b[1] - a[1])
                : [];
              const total = distEntries.reduce((s, [, n]) => s + n, 0);
              const showDist = distEntries.length >= 2;
              const resv = resvByBucket.get(idx) ?? [];
              show(
                rect,
                <span className="flex flex-col gap-0.5">
                  <span className="text-fg-muted">
                    {formatBucketRange(win, host.heatmap.length, idx)}
                  </span>
                  <span className="flex items-center gap-1.5">
                    <span className="text-fg-subtle">活跃</span>
                    {bucketDot(state) && (
                      <span
                        className={`inline-block h-1.5 w-1.5 rounded-full ${bucketDot(state)}`}
                      />
                    )}
                    <span className="text-fg">{bucketStateName(state)}</span>
                    {showDist && (
                      <span className="text-fg-subtle">· 共 {total} 采样</span>
                    )}
                  </span>
                  {showDist && (
                    <span className="flex flex-col gap-0.5 mt-0.5 pl-3 border-l border-border/50">
                      {distEntries.slice(0, 4).map(([s, n]) => (
                        <span key={s} className="flex items-center gap-1.5">
                          {bucketDot(s) && (
                            <span
                              className={`inline-block h-1.5 w-1.5 rounded-full ${bucketDot(s)}`}
                            />
                          )}
                          <span className="text-fg">{bucketStateName(s)}</span>
                          <span className="text-fg-subtle">
                            {n} 次 · {Math.round((n / total) * 100)}%
                          </span>
                        </span>
                      ))}
                    </span>
                  )}
                  {resv.length > 0 && (
                    <span className="flex flex-col gap-0.5 mt-0.5 pt-0.5 border-t border-border/40">
                      {resv.slice(0, 4).map((e, k) => (
                        <span key={k} className="flex items-center gap-1.5">
                          <span
                            className="inline-block h-1.5 w-1.5 rounded-full"
                            style={{ background: "#7C8CFF" }}
                          />
                          <span className="text-[#A9B4FF]">预约</span>
                          <span className="text-fg">{e.label}</span>
                          {e.detail && (
                            <span className="text-fg-subtle">· {e.detail}</span>
                          )}
                        </span>
                      ))}
                      {resv.length > 4 && (
                        <span className="text-fg-subtle pl-3">+{resv.length - 4} 段</span>
                      )}
                    </span>
                  )}
                </span>,
              );
            }}
            onCellLeave={hide}
          />
          <FreqBar
            testId={`freqbar-login-${host.id}`}
            counts={host.login_heatmap ?? []}
            globalMax={loginMax}
            className="mt-[3px]"
            onCellEnter={(rect, idx, count) =>
              show(
                rect,
                <span className="flex flex-col gap-0.5">
                  <span className="text-fg-muted">
                    {formatBucketRange(win, (host.login_heatmap ?? []).length, idx)}
                  </span>
                  <span className="flex items-center gap-1.5">
                    <span className="text-fg-subtle">登录</span>
                    <span className="text-fg">{count} 次</span>
                  </span>
                </span>,
              )
            }
            onCellLeave={hide}
          />
        </div>
        {/* portal 渲染到 body，放在 td 内仅为符合 tr>td 结构合法性 */}
        <CellTooltip tip={tip} />
      </td>
    </tr>
  );
});
