import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useWindowVirtualizer } from "@tanstack/react-virtual";
import {
  ChevronDown,
  ChevronRight,
  ChevronUp,
  ChevronsUpDown,
  Info,
  SearchX,
} from "lucide-react";
import type { HostListItem, SortDir, SortKey } from "../types";
import { paramsFromSearch, searchFromParams } from "../lib/filters";
import { PRIORITY } from "../lib/states";
import { vacancyColor } from "../lib/states";
import { formatDuration, formatPct } from "../lib/format";
import { useClampedAnchor } from "../lib/useClampedAnchor";
import { HostRow } from "./HostRow";
import { Skeleton } from "./ui/Skeleton";
import { Icon } from "./ui/Icon";
import { StateBadge } from "./ui/StateBadge";

interface Props {
  hosts: HostListItem[];
  loading?: boolean;
}

interface Col {
  label: string;
  key?: SortKey;
  className?: string;
  align?: "left" | "right";
  hint?: string;
}

const COLS: Col[] = [
  { label: "主机", key: "hostname" },
  { label: "IP" },
  { label: "状态", key: "state" },
  {
    label: "离开时长",
    key: "min_idle_sec",
    align: "right",
    hint: `最活跃 ssh 会话距上次键盘输入的时长。

取数:远端 w 命令的 IDLE 列(内核以 /dev/pts/N 的 atime 计时)。

注意:状态判定还会综合 tmux、后台进程等证据,不只看这一列。`,
  },
  {
    label: "活跃来源",
    hint: `当前最活跃的 pts 用户 user@ip(≥2 人时附 ×N)。

状态为「在用」但此列为 — 时,说明判定靠的是 tmux/screen 会话、终端前台进程或后台用户进程,而不是实时键盘活动。

详情见主机页的判定依据。`,
  },
  { label: "类型" },
  { label: "分组" },
  { label: "标签" },
  {
    label: "C/M/D",
    className: "w-20",
    hint: `三根纵向柱依次为 CPU、内存(M)、磁盘(D)的占用率(%),柱高 = 百分比。

阈值染色:橙 = warn、红 = danger
  CPU    70 / 90
  内存   80 / 92
  磁盘   80 / 90

鼠标悬停柱子可见具体数值。`,
  },
  { label: "空置率", key: "vacancy_rate", align: "right" },
  {
    label: "重启 / 活跃 / 登录",
    className: "w-64",
    hint: `三段对称布局,中轴为时间(按当前窗口分桶):

  上  重启  该时段内机器重启的次数
  中  活跃  该时段内机器的占用状态
  下  登录  该时段内 SSH 登录的次数

数据来自 DUT 的 wtmp(last -F)与实时 who/w。具体次数请悬停在对应格子上查看。`,
  },
];

function compareNumber(a: number | null | undefined, b: number | null | undefined, dir: SortDir): number {
  if (a == null && b == null) return 0;
  if (a == null) return 1;
  if (b == null) return -1;
  return dir === "asc" ? a - b : b - a;
}

function compareString(a: string, b: string, dir: SortDir): number {
  return dir === "asc" ? a.localeCompare(b) : b.localeCompare(a);
}

function sortHosts(hosts: HostListItem[], sort: SortKey | undefined, dir: SortDir | undefined): HostListItem[] {
  if (!sort) return hosts;
  const d: SortDir = dir ?? "asc";
  const arr = [...hosts];
  switch (sort) {
    case "hostname":
      arr.sort((a, b) => compareString(a.hostname, b.hostname, d));
      break;
    case "state":
      arr.sort((a, b) => {
        const pa = PRIORITY.indexOf(a.state);
        const pb = PRIORITY.indexOf(b.state);
        return d === "asc" ? pa - pb : pb - pa;
      });
      break;
    case "min_idle_sec":
      arr.sort((a, b) => compareNumber(a.current.min_idle_sec, b.current.min_idle_sec, d));
      break;
    case "vacancy_rate":
      // compareNumber 已把 null(无可达样本)恒排末尾,符合"无数据沉底"
      arr.sort((a, b) => compareNumber(a.vacancy_rate, b.vacancy_rate, d));
      break;
  }
  return arr;
}

// 表头感叹号 hint。浮层用 useClampedAnchor 渲染到 body,脱离表格 overflow-x-auto
// 裁剪上下文,且窄屏自动横纵 clamp、底部空间不足时翻转向上。
function HintIcon({ hint, testId, alignRight }: { hint: string; testId: string; alignRight: boolean }) {
  const [anchor, setAnchor] = useState<DOMRect | null>(null);
  const iconRef = useRef<HTMLSpanElement>(null);
  const { ref: popRef, style } = useClampedAnchor<HTMLSpanElement>(anchor, {
    side: "bottom",
    align: alignRight ? "end" : "start",
  });

  function show() {
    const r = iconRef.current?.getBoundingClientRect();
    if (r) setAnchor(r);
  }
  function hide() {
    setAnchor(null);
  }

  return (
    <span
      ref={iconRef}
      data-testid={testId}
      className="inline-flex items-center cursor-help"
      onMouseEnter={show}
      onMouseLeave={hide}
      onFocus={show}
      onBlur={hide}
      onClick={(e) => e.stopPropagation()}
      onKeyDown={(e) => e.stopPropagation()}
      tabIndex={0}
      aria-label={hint}
    >
      <Icon as={Info} size={12} className="text-fg-subtle opacity-70 hover:opacity-100" aria-hidden="true" />
      {anchor &&
        createPortal(
          <span
            ref={popRef}
            role="tooltip"
            style={{
              ...style,
              maxWidth: "calc(100vw - 16px)",
              textAlign: "left",
              wordBreak: "normal",
            }}
            className="z-[100] w-72 rounded-lg border border-border bg-surface-2 px-3 py-2
                       text-[11px] font-normal normal-case tracking-normal leading-relaxed
                       whitespace-pre-line break-words text-fg shadow-panel pointer-events-none"
          >
            {hint}
          </span>,
          document.body,
        )}
    </span>
  );
}

function nextSort(curKey: SortKey | undefined, curDir: SortDir | undefined, target: SortKey): {
  sort?: SortKey;
  sortDir?: SortDir;
} {
  if (curKey !== target) return { sort: target, sortDir: "asc" };
  if (curDir === "asc") return { sort: target, sortDir: "desc" };
  return { sort: undefined, sortDir: undefined };
}

export function HostTable({ hosts, loading = false }: Props) {
  const navigate = useNavigate();
  const [isMobile, setIsMobile] = useState(() => window.innerWidth < 768);
  useEffect(() => {
    const update = () => setIsMobile(window.innerWidth < 768);
    window.addEventListener("resize", update);
    return () => window.removeEventListener("resize", update);
  }, []);
  const [sp, setSp] = useSearchParams();
  const cur = paramsFromSearch(sp);

  const sorted = useMemo(() => sortHosts(hosts, cur.sort, cur.sortDir), [hosts, cur.sort, cur.sortDir]);

  const { normal, abnormal } = useMemo(() => {
    const n: HostListItem[] = [];
    const a: HostListItem[] = [];
    for (const h of sorted) {
      if (h.state === "UNREACH" || h.stale) a.push(h);
      else n.push(h);
    }
    return { normal: n, abnormal: a };
  }, [sorted]);

  // Build flat virtualizable item list (normal rows, optional separator,
  // abnormal rows). Hooks below MUST run on every render — keep them above
  // the early returns to satisfy React's rules of hooks.
  type ItemRow = { kind: "row"; host: HostListItem };
  type ItemSep = { kind: "sep"; count: number };
  type Item = ItemRow | ItemSep;
  const items: Item[] = useMemo(() => {
    const out: Item[] = [];
    for (const h of normal) out.push({ kind: "row", host: h });
    if (abnormal.length > 0) {
      out.push({ kind: "sep", count: abnormal.length });
      for (const h of abnormal) out.push({ kind: "row", host: h });
    }
    return out;
  }, [normal, abnormal]);

  // 全局归一化分母:列表内所有机器的桶最大值,login/reboot 各一份。
  // 让 FreqBar 跨机色深可比 —— "深红 = 登录绝对多",而不是"该机自身峰值"。
  // 复杂度 O(N × buckets),N 通常 <= 几百、buckets 24/168,实测 <1ms。
  const { loginMax, rebootMax } = useMemo(() => {
    let lm = 0;
    let rm = 0;
    for (const h of hosts) {
      const lh = h.login_heatmap;
      if (lh) for (const c of lh) if (c > lm) lm = c;
      const rh = h.reboot_heatmap;
      if (rh) for (const c of rh) if (c > rm) rm = c;
    }
    return { loginMax: lm, rebootMax: rm };
  }, [hosts]);

  const scrollRef = useRef<HTMLDivElement>(null);
  const ROW_PX = 44;
  const rowVirtualizer = useWindowVirtualizer({
    count: items.length,
    estimateSize: () => ROW_PX,
    overscan: 12,
    scrollMargin: scrollRef.current?.offsetTop ?? 0,
  });

  if (loading) {
    return (
      <div
        data-testid="host-table-skeleton"
        className="bg-surface border border-border rounded-lg overflow-hidden shadow-panel"
      >
        <table className="w-full">
          <tbody>
            {Array.from({ length: 8 }).map((_, i) => (
              <tr key={i} className="odd:bg-transparent even:bg-[var(--row-stripe)]">
                {COLS.map((_c, j) => (
                  <td key={j} className="px-3 py-2">
                    <Skeleton className="h-3 w-20" />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  if (sorted.length === 0) {
    return (
      <div
        data-testid="empty-hosts"
        className="py-12 flex flex-col items-center gap-2 text-fg-muted
                   bg-surface border border-border rounded-lg shadow-panel"
      >
        <Icon as={SearchX} size={40} className="opacity-50" />
        <div className="text-sm">没有匹配的主机</div>
      </div>
    );
  }

  function clickSort(target: SortKey) {
    const next = nextSort(cur.sort, cur.sortDir, target);
    setSp(searchFromParams({ ...cur, ...next }), { replace: true });
  }

  const virtualItems = rowVirtualizer.getVirtualItems();
  const totalSize = rowVirtualizer.getTotalSize();
  // First-render fallback: before useEffect measures the scroll container,
  // getVirtualItems() is empty. For small lists we just render everything;
  // for big lists we render a fixed initial window so users (and tests) see
  // rows immediately rather than a blank table until the next layout pass.
  const FIRST_RENDER_WINDOW = 60;
  const usingFallback = virtualItems.length === 0 && items.length > 0;
  const fallbackEnd = Math.min(items.length, FIRST_RENDER_WINDOW);
  const renderedRange = usingFallback
    ? Array.from({ length: fallbackEnd }, (_, i) => ({ index: i, start: 0, end: 0 }))
    : virtualItems;
  const scrollMargin = rowVirtualizer.options.scrollMargin;
  const paddingTop =
    !usingFallback && virtualItems.length > 0
      ? virtualItems[0].start - scrollMargin
      : 0;
  const paddingBottom =
    !usingFallback && virtualItems.length > 0
      ? totalSize - (virtualItems[virtualItems.length - 1].end - scrollMargin)
      : 0;

  return (
    <>
      {isMobile && <div data-testid="host-mobile-list" className="space-y-2">
        {items.map((item, index) => {
          if (item.kind === "sep") {
            return (
              <div
                key={`mobile-sep-${index}`}
                className="px-1 pt-3 font-mono text-[10px] tracking-[0.04em] text-fg-subtle"
              >
                ↳ 失联 / 沉寂 · {item.count}
              </div>
            );
          }
          const host = item.host;
          const current = host.current;
          const ip = host.ssh_target.includes("@")
            ? host.ssh_target.split("@", 2)[1]
            : host.ssh_target;
          const active = current.top_user
            ? `${current.top_user}${current.top_user_from ? `@${current.top_user_from}` : ""}`
            : "—";
          return (
            <button
              key={host.id}
              type="button"
              data-testid={`host-card-${host.id}`}
              onClick={() => navigate(`/hosts/${host.id}`)}
              className="block w-full rounded-lg border border-border bg-surface px-3 py-3 text-left
                         shadow-panel transition-colors hover:border-accent/40 hover:bg-[var(--row-hover)]
                         focus:outline-none focus-visible:ring-1 focus-visible:ring-accent/60"
            >
              <span className="flex items-start justify-between gap-3">
                <span className="min-w-0">
                  <span className="block truncate font-mono text-sm font-semibold text-fg">
                    {host.hostname}
                  </span>
                  <span className="mt-0.5 block truncate font-mono text-[11px] text-fg-muted">
                    {ip}
                  </span>
                </span>
                <span className="flex shrink-0 items-center gap-2">
                  <StateBadge state={host.state} stale={host.stale} overlay={host.overlay} />
                  <Icon as={ChevronRight} size={15} className="text-fg-subtle" aria-hidden="true" />
                </span>
              </span>
              <span className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-[11px]">
                <span className="text-fg-muted">活跃 {active}</span>
                <span className="text-right text-fg-muted">离开 {formatDuration(current.min_idle_sec)}</span>
                <span className="truncate text-fg-subtle">
                  类型 {host.category ?? "—"} · 分组 {host.group ?? "—"}
                </span>
                <span className="text-right text-fg-subtle">
                  空置率 {host.vacancy_rate == null ? "—" : (
                    <span style={{ color: vacancyColor(host.vacancy_rate) }}>
                      {formatPct(host.vacancy_rate)}
                    </span>
                  )}
                </span>
              </span>
            </button>
          );
        })}
      </div>}

      {!isMobile && <div
        ref={scrollRef}
        data-testid="host-table-desktop"
        className="bg-surface border border-border rounded-lg shadow-panel"
      >
      <table
        data-testid="host-table"
        className="w-full min-w-[880px]"
        style={{ borderCollapse: "separate", borderSpacing: 0 }}
      >
        <thead className="sticky top-[72px] z-20">
          <tr className="[&>th]:bg-surface-2 [&>th]:shadow-[inset_0_-1px_0_var(--border)]">
            {COLS.map((c) => {
              const sortable = !!c.key;
              const active = sortable && cur.sort === c.key;
              const SortIcon = !sortable ? null : !active ? ChevronsUpDown : cur.sortDir === "desc" ? ChevronDown : ChevronUp;
              return (
                <th
                  key={c.label}
                  data-testid={sortable ? `col-sort-${c.key}` : undefined}
                  data-sort-state={active ? cur.sortDir : sortable ? "none" : undefined}
                  onClick={sortable ? () => clickSort(c.key as SortKey) : undefined}
                  className={`px-3 py-2 align-middle font-mono text-[10px] uppercase tracking-[0.18em] text-fg-subtle font-semibold ${
                    c.align === "right" ? "text-right" : "text-left"
                  } ${c.className ?? ""} ${
                    sortable ? "cursor-pointer select-none hover:text-fg" : ""
                  }`}
                  aria-sort={active ? (cur.sortDir === "desc" ? "descending" : "ascending") : undefined}
                >
                  <span className={`flex items-center gap-1 h-4 ${c.align === "right" ? "flex-row-reverse" : ""}`}>
                    <span className="leading-none">{c.label}</span>
                    {c.hint && (
                      <HintIcon
                        hint={c.hint}
                        testId={`col-hint-${c.key ?? c.label}`}
                        alignRight={c.align === "right"}
                      />
                    )}
                    {SortIcon && <Icon as={SortIcon} size={12} className={`shrink-0 ${active ? "text-fg" : "text-fg-subtle"}`} aria-hidden="true" />}
                  </span>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {paddingTop > 0 && (
            <tr aria-hidden="true" style={{ height: paddingTop }}>
              <td colSpan={COLS.length} />
            </tr>
          )}
          {renderedRange.map((vi) => {
            const it = items[vi.index];
            if (it.kind === "sep") {
              return (
                <tr key={`sep-${vi.index}`} data-testid="group-sep-abnormal">
                  <td
                    colSpan={COLS.length}
                    className="px-3 pt-4 pb-1 font-mono text-[10px] tracking-[0.04em] text-fg-subtle"
                  >
                    ↳ 失联 / 沉寂 · {it.count}
                  </td>
                </tr>
              );
            }
            return (
              <HostRow
                key={it.host.id}
                host={it.host}
                window={cur.window}
                loginMax={loginMax}
                rebootMax={rebootMax}
              />
            );
          })}
          {paddingBottom > 0 && (
            <tr aria-hidden="true" style={{ height: paddingBottom }}>
              <td colSpan={COLS.length} />
            </tr>
          )}
        </tbody>
      </table>
      </div>}
    </>
  );
}
