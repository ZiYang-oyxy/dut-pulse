import {
  useCallback,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";

/**
 * 轻量「逐桶悬停」浮层 —— 仿 relay-pulse 趋势列体验：
 *   · 零延迟：onMouseEnter 立即 setState 显示（无 setTimeout）。
 *   · createPortal 到 body + position:fixed，逃出主机表的 overflow-x-auto 裁剪。
 *   · 跟随鼠标所在桶定位（由调用方传入该 cell 的 getBoundingClientRect）。
 *   · 顶部越界时自动翻转到下方，带 relay-pulse 式小三角。
 *
 * 本工程无 i18n / 无移动端 sheet 需求，故比 relay-pulse 的 Tooltip 大幅简化。
 */

export interface CellTooltipState {
  open: boolean;
  x: number; // 触发 cell 水平中心（视口坐标）
  y: number; // 触发 cell 顶部 - 间距（向上展开锚点）
  bottom: number; // 触发 cell 底部 + 间距（翻转向下时锚点）
  content: ReactNode;
}

const HIDDEN: CellTooltipState = {
  open: false,
  x: 0,
  y: 0,
  bottom: 0,
  content: null,
};

export function useCellTooltip() {
  const [tip, setTip] = useState<CellTooltipState>(HIDDEN);

  const show = useCallback((rect: DOMRect, content: ReactNode) => {
    setTip({
      open: true,
      x: rect.left + rect.width / 2,
      y: rect.top - 8,
      bottom: rect.bottom + 8,
      content,
    });
  }, []);

  const hide = useCallback(() => {
    setTip((prev) => (prev.open ? { ...prev, open: false } : prev));
  }, []);

  return { tip, show, hide };
}

export function CellTooltip({ tip }: { tip: CellTooltipState }) {
  const ref = useRef<HTMLDivElement>(null);
  const [flipBelow, setFlipBelow] = useState(false);
  // 水平偏移:hover 视口最左/最右 cell 时,translate(-50%) 会让浮层一半飘出视口,
  // 触发横向滚动条 → 布局回流闪烁。在这里测出溢出量,把它从 translate 中扣掉,
  // 浮层贴住视口边,小三角依旧锚在 cell 中心。
  const [shiftX, setShiftX] = useState(0);

  // 检测向上展开是否会越出视口顶部（或侵入表头区域）→ 翻转到下方。
  // 用 tbody top 作安全边界；用 prev===next 守卫避免 ping-pong。
  useLayoutEffect(() => {
    if (!tip.open || !ref.current) return;
    const el = ref.current;
    const safeTop =
      document.querySelector("tbody")?.getBoundingClientRect().top ?? 8;
    const wouldBeTop = tip.y - el.offsetHeight;
    const shouldFlip = wouldBeTop < safeTop;
    setFlipBelow((prev) => (prev === shouldFlip ? prev : shouldFlip));

    const half = el.offsetWidth / 2;
    const margin = 8;
    const vw = document.documentElement.clientWidth;
    const overflowLeft = half + margin - tip.x;
    const overflowRight = tip.x + half + margin - vw;
    const next =
      overflowLeft > 0 ? overflowLeft : overflowRight > 0 ? -overflowRight : 0;
    setShiftX((prev) => (prev === next ? prev : next));
  }, [tip.open, tip.x, tip.y, tip.bottom, tip.content]);

  if (!tip.open || tip.content == null) return null;

  return createPortal(
    <div
      ref={ref}
      data-testid="cell-tooltip"
      className="pointer-events-none fixed z-50"
      style={{
        left: tip.x,
        top: flipBelow ? tip.bottom : tip.y,
        transform: flipBelow
          ? `translate(calc(-50% + ${shiftX}px), 0)`
          : `translate(calc(-50% + ${shiftX}px), -100%)`,
      }}
    >
      {/* 实底不透明背景:浮层常悬在彩色热力条上方,半透明+毛玻璃会把底下
          橙绿色块透出来形成脏色、压低文字对比度。故用纯 surface-3 实底。 */}
      <div className="relative whitespace-nowrap rounded-lg border border-border-strong bg-surface-3 px-2.5 py-1.5 text-xs text-fg shadow-[0_8px_24px_rgba(0,0,0,.55)]">
        {tip.content}
        {/* 小三角:浮层被边界夹紧时,反向扣回偏移以继续锚在 cell 中心 */}
        <div
          className={`absolute h-2 w-2 rotate-45 border-border-strong bg-surface-3 ${
            flipBelow
              ? "-top-1 border-l border-t"
              : "-bottom-1 border-b border-r"
          }`}
          style={{
            left: "50%",
            transform: `translateX(calc(-50% - ${shiftX}px)) rotate(45deg)`,
          }}
        />
      </div>
    </div>,
    document.body,
  );
}
