import { useLayoutEffect, useRef, useState, type CSSProperties } from "react";

// 静态触发的浮层定位 hook —— 测自身尺寸,把 left/top 在视口内 clamp,
// 必要时纵向翻转。CellTooltip 的动态 cell 跟随场景仍用 useCellTooltip,
// 此 hook 解决"按钮/图标点开 → 窄屏贴边/底部溢出"问题。

export type Side = "top" | "bottom";
export type Align = "start" | "center" | "end";

export interface ClampPrefer {
  side: Side;
  align: Align;
}

export interface ClampResult<E extends HTMLElement = HTMLElement> {
  ref: React.RefObject<E>;
  style: CSSProperties;
  flipped: boolean;
}

export function useClampedAnchor<E extends HTMLElement = HTMLElement>(
  anchorRect: DOMRect | null,
  prefer: ClampPrefer,
  gap = 8,
  margin = 8,
): ClampResult<E> {
  const ref = useRef<E>(null);
  const [style, setStyle] = useState<CSSProperties>({
    position: "fixed",
    left: 0,
    top: 0,
    visibility: "hidden",
  });
  const [flipped, setFlipped] = useState(false);

  useLayoutEffect(() => {
    if (!anchorRect || !ref.current) return;
    const el = ref.current;
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    const vw = document.documentElement.clientWidth;
    const vh = document.documentElement.clientHeight;

    // 横向锚点
    let left: number;
    if (prefer.align === "start") left = anchorRect.left;
    else if (prefer.align === "end") left = anchorRect.right - w;
    else left = anchorRect.left + anchorRect.width / 2 - w / 2;
    const maxLeft = Math.max(margin, vw - w - margin);
    if (left < margin) left = margin;
    else if (left > maxLeft) left = maxLeft;

    // 纵向锚点 + 翻转
    let nextFlipped = false;
    let top: number;
    if (prefer.side === "top") {
      const above = anchorRect.top - gap - h;
      if (above < margin) {
        top = anchorRect.bottom + gap;
        nextFlipped = true;
      } else {
        top = above;
      }
    } else {
      const below = anchorRect.bottom + gap;
      if (below + h > vh - margin) {
        top = anchorRect.top - gap - h;
        nextFlipped = true;
      } else {
        top = below;
      }
    }
    // 顶部仍越界(极矮视口)就贴顶
    if (top < margin) top = margin;
    if (top + h > vh - margin) top = Math.max(margin, vh - h - margin);

    setStyle({ position: "fixed", left, top });
    setFlipped(nextFlipped);
  }, [anchorRect, prefer.side, prefer.align, gap, margin]);

  return { ref, style, flipped };
}
