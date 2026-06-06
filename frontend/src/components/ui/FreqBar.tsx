import type { MouseEvent } from "react";
import { loginHeatColor, rebootHeatColor } from "../../lib/states";

interface Props {
  counts: number[];
  variant?: "login" | "reboot";
  className?: string;
  ariaLabel?: string;
  testId?: string;
  /** 逐桶悬停回调（零延迟富信息浮层）。idx 即原始索引（FreqBar 不裁剪）。 */
  onCellEnter?: (rect: DOMRect, idx: number, count: number) => void;
  onCellLeave?: () => void;
}

/**
 * 登录频次热力条 — 与 Heatbar 同构(等宽 cell、桶数一致、时间轴对齐)，用单色红
 * (busy #FF5577)按计数归一化色深:登录越多越红,与"机器越忙越红"趋势一致。
 *
 * 归一化分母 = 该机窗口内最大登录次数(每机自归一化)：跨机绝对次数差异大，全局
 * 归一会让多数机恒为最浅；自归一突出"这台机最近哪段最频繁"。代价是色深不可横向
 * 比较，故 tooltip 给出绝对次数补足。
 *
 * 不做 Heatbar 的前导 NONE 裁剪：频次无 NONE 概念，0 次桶呈底色即合理。
 *
 * gap 自适应:桶多时(如 7d=168 桶)固定 2px 间隙会吃光整条宽度、把 flex-1 cell 压成
 * 0 宽而"看不见"。故桶数 > GAP_THRESHOLD 时取消间隙、cell 连续排布,保证窄桶仍可见。
 */
const GAP_THRESHOLD = 48;

export function FreqBar({
  counts,
  variant = "login",
  className = "",
  ariaLabel,
  testId,
  onCellEnter,
  onCellLeave,
}: Props) {
  if (!counts?.length) return null;
  const max = Math.max(1, ...counts);
  const gapClass = counts.length > GAP_THRESHOLD ? "gap-0" : "gap-[2px]";
  const colorFn = variant === "reboot" ? rebootHeatColor : loginHeatColor;
  const label = ariaLabel ?? (variant === "reboot" ? "reboot frequency" : "login frequency");
  const titleSuffix = variant === "reboot" ? "次重启" : "次登录";
  const cellTestIdPrefix = testId ?? "freqbar";

  // 事件委托:同 Heatbar,容器级单 handler 取代 per-cell 闭包。
  // 7d=168 桶时尤为明显,N>500 台时累计省下数十万个 listener/闭包。
  function handleOver(e: MouseEvent<HTMLDivElement>) {
    if (!onCellEnter) return;
    const cell = (e.target as HTMLElement).closest<HTMLElement>("[data-idx]");
    if (!cell) return;
    onCellEnter(
      cell.getBoundingClientRect(),
      Number(cell.dataset.idx),
      Number(cell.dataset.count),
    );
  }

  return (
    <div
      role="img"
      aria-label={label}
      data-testid={testId ?? "freqbar"}
      data-len={counts.length}
      className={`flex items-stretch h-[8px] rounded-[3px] overflow-hidden bg-border/30 ${gapClass} w-full ${className}`}
      onMouseOver={onCellEnter ? handleOver : undefined}
      onMouseLeave={onCellEnter ? onCellLeave : undefined}
    >
      {counts.map((c, i) => (
        <div
          key={i}
          data-testid={`${cellTestIdPrefix}-cell-${i}`}
          data-count={c}
          data-idx={i}
          className="flex-1"
          style={{ backgroundColor: colorFn(c, max) }}
          title={onCellEnter ? undefined : `${c} ${titleSuffix}`}
        />
      ))}
    </div>
  );
}
