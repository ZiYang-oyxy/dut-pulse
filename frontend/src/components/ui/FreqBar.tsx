import type { MouseEvent } from "react";
import { loginHeatColor, rebootHeatColor } from "../../lib/states";

interface Props {
  counts: number[];
  variant?: "login" | "reboot";
  className?: string;
  ariaLabel?: string;
  testId?: string;
  /**
   * 全局归一化分母 = 当前列表内所有机器的桶最大计数(同一 variant 共享)。
   * 跨机色深可比;HostTable 在渲染前一次性算出并下传。
   * 缺省回退为自归一(详情页等单机场景),保持向后兼容。
   */
  globalMax?: number;
  /** 逐桶悬停回调（零延迟富信息浮层）。idx 即原始索引（FreqBar 不裁剪）。 */
  onCellEnter?: (rect: DOMRect, idx: number, count: number) => void;
  onCellLeave?: () => void;
}

/**
 * 登录频次热力条 — 与 Heatbar 同构(等宽 cell、桶数一致、时间轴对齐)，用单色红
 * (busy #FF5577)按计数归一化色深:登录越多越红,与"机器越忙越红"趋势一致。
 *
 * 归一化策略:全局对数归一 + floor 兜底(见 states.ts loginHeatColor)。
 *   - 列表场景由调用方传 globalMax,跨机色深可比("深红 = 登录多",符合直觉)。
 *   - 单机场景不传 globalMax 时退化为自归一,行为兼容旧调用。
 *
 * 不做 Heatbar 的前导 NONE 裁剪：频次无 NONE 概念，0 次桶呈底色即合理。
 *
 * gap 自适应:桶过多时(>96)固定 2px 间隙会把 flex-1 cell 压成 0 宽而"看不见",
 * 此时取消间隙、cell 连续排布。当前 window 桶数最大为 7d=84,落在阈值内,与同行
 * Heatbar(永远 gap-2px)视觉一致 — 三条 bar 桶宽对齐,不再出现"7d 看着比 24h/30d 实心"的错觉。
 */
const GAP_THRESHOLD = 96;

export function FreqBar({
  counts,
  variant = "login",
  className = "",
  ariaLabel,
  testId,
  globalMax,
  onCellEnter,
  onCellLeave,
}: Props) {
  if (!counts?.length) return null;
  const max = globalMax && globalMax > 0 ? globalMax : Math.max(1, ...counts);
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
