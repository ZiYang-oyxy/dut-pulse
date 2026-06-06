import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { Info } from "lucide-react";
import type { State } from "../types";
import { STATE_INFO, STALE_INFO, stateDot } from "../lib/states";
import { useClampedAnchor } from "../lib/useClampedAnchor";

const STATES: State[] = ["BUSY", "OCCUPIED", "IDLE_R", "FREE", "UNREACH", "AUTHFAIL"];

export function StateLegend() {
  const [open, setOpen] = useState(false);
  const btnRef = useRef<HTMLButtonElement>(null);
  const [anchor, setAnchor] = useState<DOMRect | null>(null);
  // 浮层宽度自适应:窄屏(< 336px)不再硬性 320px,改 min(320px, 100vw - 16px),
  // 由 hook 把横纵都 clamp 到视口内。
  const { ref: popRef, style } = useClampedAnchor<HTMLDivElement>(anchor, {
    side: "bottom",
    align: "start",
  });

  useEffect(() => {
    if (!open) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false);
    }
    function onClick(e: MouseEvent) {
      if (btnRef.current?.contains(e.target as Node)) return;
      const pop = document.getElementById("state-legend-popover");
      if (pop?.contains(e.target as Node)) return;
      setOpen(false);
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onClick);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onClick);
    };
  }, [open]);

  function toggle() {
    if (!open && btnRef.current) {
      setAnchor(btnRef.current.getBoundingClientRect());
    } else {
      setAnchor(null);
    }
    setOpen((v) => !v);
  }

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        data-testid="state-legend-toggle"
        aria-expanded={open}
        onClick={toggle}
        className="inline-flex items-center gap-1 px-2 py-1 rounded-sm
                   font-mono text-[10px] font-bold tracking-[0.04em]
                   bg-surface-2 border border-border text-fg-subtle
                   hover:text-fg hover:border-border-strong transition-colors"
      >
        <Info size={11} strokeWidth={2} aria-hidden="true" />
        <span>状态说明</span>
      </button>

      {open &&
        createPortal(
          <div
            ref={popRef}
            id="state-legend-popover"
            data-testid="state-legend-popover"
            role="dialog"
            aria-label="状态说明"
            style={{ ...style, width: "min(320px, calc(100vw - 16px))" }}
            className="z-[9999] bg-surface border border-border-strong
                       rounded-xl shadow-[0_20px_50px_rgba(0,0,0,.55)] overflow-hidden"
          >
            <div className="px-3.5 pt-3 pb-2 border-b border-border">
              <div className="font-semibold text-fg text-sm">状态说明</div>
              <div className="text-fg-subtle text-[11px] mt-0.5">
                按“是否在用 × 负载高低”判定
              </div>
            </div>

            {STATES.map((s) => (
              <div
                key={s}
                data-testid={`legend-row-${s}`}
                className="grid grid-cols-[14px_44px_1fr] gap-2.5 items-center px-3.5 py-1.5 text-xs"
              >
                <span className={`w-2.5 h-2.5 rounded-full ${stateDot(s)}`} aria-hidden="true" />
                <span className="font-semibold text-fg">{STATE_INFO[s].label}</span>
                <span className="text-fg-muted text-[11px]">{STATE_INFO[s].desc}</span>
              </div>
            ))}

            <div className="px-3.5 pt-1.5 pb-0.5 font-mono text-[9px] uppercase tracking-[0.16em] text-fg-subtle">
              ┄ 以下为叠加标记 ┄
            </div>
            <div
              data-testid="legend-row-STALE"
              className="grid grid-cols-[14px_44px_1fr] gap-2.5 items-center px-3.5 py-1.5 text-xs"
            >
              <span
                className="w-2.5 h-2.5 rounded-full border border-dashed border-state-stale"
                aria-hidden="true"
              />
              <span className="font-semibold text-fg-muted">{STALE_INFO.label}</span>
              <span className="text-fg-muted text-[11px]">{STALE_INFO.desc}</span>
            </div>

            <div className="px-3.5 py-2.5 border-t border-border">
              <Link
                to="/about#logic"
                data-testid="legend-logic-link"
                onClick={() => setOpen(false)}
                className="text-accent text-xs font-semibold hover:underline"
              >
                查看判定逻辑 →
              </Link>
            </div>
          </div>,
          document.body,
        )}
    </>
  );
}
