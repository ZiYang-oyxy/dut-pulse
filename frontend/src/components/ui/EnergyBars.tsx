import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { cpuLevel, memLevel, diskLevel, type Level } from "../../lib/thresholds";
import { useClampedAnchor } from "../../lib/useClampedAnchor";

interface Props {
  cpu: number | null;
  mem: number | null;
  disk: number | null;
  testId: string;
}

// fill 背景色用 CSS 变量走 inline style,而非 Tailwind class。
// 原因:这些值过去以 `${LEVEL_BG[level]}` 动态拼进 className,Tailwind 的静态
// 扫描(content: src/**/*.tsx)只认源码中完整出现的类名字面量,`bg-state-busy`
// 等从未以字面量出现 → 对应 CSS 从未生成 → fill 背景恒为 transparent,柱子高度
// 正确却完全不可见。改用 var(--state-*) inline style,与 HostRow/StateTimeline
// 一致,彻底免疫动态类名失效。ok 档保留原 40% 透明灰(color-mix 实现)。
const LEVEL_BG: Record<Level, string> = {
  ok: "color-mix(in srgb, var(--fg-subtle) 40%, transparent)",
  warn: "color-mix(in srgb, var(--state-occupied) 70%, transparent)",
  danger: "color-mix(in srgb, var(--state-busy) 70%, transparent)",
};

const LABEL: Record<"cpu" | "mem" | "disk", string> = {
  cpu: "CPU",
  mem: "内存",
  disk: "磁盘",
};

function fmt(value: number | null, kind: "cpu" | "mem" | "disk"): string {
  const v = value == null ? "—" : `${Math.round(value)}%`;
  return `${LABEL[kind]} ${v}`;
}

// tooltip 通过 useClampedAnchor 渲染到 body,逃出表格 overflow-x-auto;
// 不用原生 title —— macOS 上延迟 1s+ 才显示,且 overflow 容器内行为不稳定。
function Bar({
  value,
  level,
  testId,
  tip,
}: {
  value: number | null;
  level: Level;
  testId: string;
  tip: string;
}) {
  const pct = value == null ? 0 : Math.max(0, Math.min(100, value));
  const ref = useRef<HTMLDivElement>(null);
  const [anchor, setAnchor] = useState<DOMRect | null>(null);
  const { ref: popRef, style } = useClampedAnchor<HTMLSpanElement>(anchor, {
    side: "top",
    align: "center",
  });

  function show() {
    const r = ref.current?.getBoundingClientRect();
    if (r) setAnchor(r);
  }
  function hide() {
    setAnchor(null);
  }

  return (
    <div
      ref={ref}
      data-testid={testId}
      data-level={level}
      data-tip={tip}
      aria-label={tip}
      onMouseEnter={show}
      onMouseLeave={hide}
      onFocus={show}
      onBlur={hide}
      tabIndex={0}
      className="relative w-2.5 h-8 bg-surface-2 border border-border rounded-[2px] overflow-hidden cursor-help focus:outline-none focus:ring-1 focus:ring-fg-subtle"
    >
      <div
        data-testid={`${testId}-fill`}
        style={{ height: `${pct}%`, background: LEVEL_BG[level] }}
        className="absolute inset-x-0 bottom-0 transition-[height]"
      />
      {anchor &&
        createPortal(
          <span
            ref={popRef}
            role="tooltip"
            style={style}
            className="z-[100] whitespace-nowrap rounded-md border border-border bg-surface-2
                       px-2 py-1 text-[11px] font-mono tabular-nums text-fg shadow-panel
                       pointer-events-none"
          >
            {tip}
          </span>,
          document.body,
        )}
    </div>
  );
}

export function EnergyBars({ cpu, mem, disk, testId }: Props) {
  const summary = `${fmt(cpu, "cpu")} / ${fmt(mem, "mem")} / ${fmt(disk, "disk")}`;
  return (
    <div
      className="inline-flex items-end gap-1"
      data-testid={`${testId}-summary`}
      aria-label={summary}
    >
      <Bar value={cpu} level={cpuLevel(cpu)} testId={`${testId}-cpu`} tip={fmt(cpu, "cpu")} />
      <Bar value={mem} level={memLevel(mem)} testId={`${testId}-mem`} tip={fmt(mem, "mem")} />
      <Bar value={disk} level={diskLevel(disk)} testId={`${testId}-disk`} tip={fmt(disk, "disk")} />
    </div>
  );
}
