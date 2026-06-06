import type { State } from "../types";
import { STATE_INFO } from "../lib/states";
import { translateReason, type TranslatedReason } from "../lib/decisionTranslate";

interface Props {
  reasons: string[];
  state: State;
}

// state → CSS 变量。边框/chip 背景过去用动态拼接的 Tailwind class
// (border-l-state-* / bg-state-*),Tailwind 静态扫描只认源码中完整出现的类名:
// border-l-state-* 全 src 仅此处映射出现 → 从未生成 → 左侧状态色边框恒失效;
// bg-state-* 因他处有字面量而"搭便车"侥幸可用,但同样脆弱。统一改为 var(--state-*)
// inline style(与 HostRow/StateTimeline 一致),彻底免疫动态类名失效。
const STATE_VAR: Record<State, string> = {
  BUSY: "var(--state-busy)",
  OCCUPIED: "var(--state-occupied)",
  IDLE_R: "var(--state-idle)",
  FREE: "var(--state-free)",
  UNREACH: "var(--state-unreach)",
  AUTHFAIL: "var(--state-authfail)",
};

const MARK_GLYPH: Record<"hit" | "miss", string> = { hit: "✓", miss: "✗" };
const MARK_CLASS: Record<"hit" | "miss", string> = {
  hit: "text-state-occupied",
  miss: "text-fg-subtle",
};

function partitionReasons(reasons: string[]): {
  resultIdx: number;
  translated: TranslatedReason[];
} {
  const translated = reasons.map(translateReason);
  let resultIdx = -1;
  for (let i = translated.length - 1; i >= 0; i--) {
    if (translated[i].kind === "result") {
      resultIdx = i;
      break;
    }
  }
  return { resultIdx, translated };
}

export function DecisionPanel({ reasons, state }: Props) {
  if (reasons.length === 0) return null;
  const { resultIdx, translated } = partitionReasons(reasons);
  const result = resultIdx >= 0 ? translated[resultIdx] : null;
  const evidence = translated.filter((_, i) => i !== resultIdx);

  return (
    <div data-testid="decision-panel" className="space-y-3">
      <div
        className="bg-surface border border-border rounded-lg p-4 shadow-panel border-l-4"
        style={{ borderLeftColor: STATE_VAR[state] }}
      >
        <div className="flex items-center gap-2 mb-1.5">
          <span
            className="text-white text-[11px] font-semibold px-2 py-0.5 rounded tracking-wider"
            style={{ background: STATE_VAR[state] }}
          >
            {result && result.kind === "result" ? result.stateLabel : STATE_INFO[state].label}
          </span>
          <span className="text-[15px] font-semibold text-fg">
            {result && result.kind === "result" ? result.headline : `${state} · 无可用判定细节`}
          </span>
        </div>
        <div className="text-[13px] text-fg-muted leading-relaxed">
          {result && result.kind === "result" ? (
            <>
              <span className="text-fg-subtle">触发条件:</span> {result.trigger}
            </>
          ) : (
            <span className="text-fg-subtle">无可用判定细节</span>
          )}
        </div>
      </div>

      {evidence.length > 0 && (
        <div className="bg-surface border border-border rounded-lg p-4 shadow-panel">
          <div className="font-mono text-[10px] uppercase tracking-[0.14em] text-fg-subtle mb-2">
            证据(按判定顺序)
          </div>
          <ul className="space-y-1 font-mono text-[12px] leading-relaxed">
            {evidence.map((t, i) => {
              if (t.kind === "result") {
                return (
                  <li key={i} className="flex items-start gap-2">
                    <span className="shrink-0 w-3 text-fg-subtle">→</span>
                    <span className="text-fg-subtle italic break-words">{t.raw}</span>
                  </li>
                );
              }
              const k = t.kind;
              return (
                <li key={i} className="flex items-start gap-2">
                  <span className={`shrink-0 w-3 ${MARK_CLASS[k]}`}>{MARK_GLYPH[k]}</span>
                  <span
                    className={
                      t.matched ? "text-fg-muted break-words" : "text-fg-subtle italic break-words"
                    }
                  >
                    {t.text}
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
