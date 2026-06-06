import type { State } from "../types";
import { STATE_INFO } from "./states";

export type Kind = "hit" | "miss" | "result";

export type TranslatedReason =
  | { kind: "hit" | "miss"; text: string; raw: string; matched: boolean }
  | {
      kind: "result";
      text: string;
      raw: string;
      matched: boolean;
      state: State;
      stateLabel: string;   // 中文短名(占用/在用/空跑/空闲/失联)
      headline: string;     // 例 "有人正在跑高负载"(chip 已显示状态短名,无需重复)
      trigger: string;      // 例 "5 分钟平均负载 3.20,已超过繁忙阈值 4.0(= 0.1 × 32 核)"
    };

const STATE_HEADLINE: Record<State, string> = {
  BUSY: "有人正在跑高负载",
  OCCUPIED: "有人在用但负载不高",
  IDLE_R: "没人用但负载在跑",
  FREE: "没人用且负载低",
  UNREACH: "无法判定",
  AUTHFAIL: "SSH 通但登录被拒",
};

// 把后端 reason 里的浮点数字面量规范化为最多 2 位小数,
// 解决 0.1 × 192 = 19.200000000000003 这类显示噪音。
function fmtNum(s: string): string {
  const n = Number(s);
  if (!Number.isFinite(n)) return s;
  // 整数显示为整数;否则 toFixed(2) 后裁掉尾零("4.00" → "4")
  if (Number.isInteger(n)) return String(n);
  return n.toFixed(2).replace(/\.?0+$/, "") || "0";
}

// STALE 不是 State 联合成员;→ STALE 由 matchStale 专门处理,
// 到达 fallback 时视为异常情况,归入 miss。
const RESULT_STATE_PATTERN = /→\s*(BUSY|OCCUPIED|IDLE_R|FREE|UNREACH)\b/;

// 启发式 fallback —— 沿用旧 DecisionPanel.classify
function fallbackKind(raw: string): Kind {
  if (RESULT_STATE_PATTERN.test(raw)) return "result";
  if (/treated as no one|no usable signals|no login for|ssh unreachable|→\s*STALE\b/i.test(raw)) {
    return "miss";
  }
  return "hit";
}

function extractTrailingState(raw: string): State | null {
  const m = RESULT_STATE_PATTERN.exec(raw);
  return m ? (m[1] as State) : null;
}

// —— 各类句式匹配 ——

type Match = (raw: string) => TranslatedReason | null;

const matchStale: Match = (raw) => {
  const m = /^no login for (\d+)d ≥ (\d+)d → STALE$/.exec(raw);
  if (!m) return null;
  return {
    kind: "result",
    text: raw,
    raw,
    matched: true,
    state: "UNREACH",  // STALE 叠加在主 state 上,这里用占位以保持 result 类型形状
    stateLabel: "沉寂",
    headline: "长期无人登录",
    trigger: `已 ${m[1]} 天无人登录,超过沉寂阈值 ${m[2]} 天`,
  };
};

const matchSshUnreachable: Match = (raw) => {
  if (raw !== "ssh unreachable → UNREACH") return null;
  return {
    kind: "result",
    text: raw,
    raw,
    matched: true,
    state: "UNREACH",
    stateLabel: STATE_INFO.UNREACH.label,
    headline: "SSH 无法连接",
    trigger: "采集时 SSH 不可达,后续判定全部跳过",
  };
};

const matchNoSignals: Match = (raw) => {
  if (raw !== "no usable signals → UNREACH") return null;
  return {
    kind: "result",
    text: raw,
    raw,
    matched: true,
    state: "UNREACH",
    stateLabel: STATE_INFO.UNREACH.label,
    headline: "信号不足",
    trigger: "负载、登录都没采到,无法判定",
  };
};

const matchActivePts: Match = (raw) => {
  const m = /^(\d+) active pts user\(s\); min_idle=(\d+)s ≤ (\d+)m$/.exec(raw);
  if (!m) return null;
  return {
    kind: "hit",
    text: `${m[1]} 个用户登录中(最短闲置 ${m[2]} 秒,在 ${m[3]} 分钟阈值内)`,
    raw,
    matched: true,
  };
};

const matchTreatedNoOne: Match = (raw) => {
  const m = /^(\d+) pts user\(s\) but min_idle=(\d+)s > (\d+)m → treated as no one$/.exec(raw);
  if (!m) return null;
  return {
    kind: "miss",
    text: `${m[1]} 个用户登录但最短闲置 ${m[2]} 秒超过 ${m[3]} 分钟,视为无人`,
    raw,
    matched: true,
  };
};

const matchPtsRunning: Match = (raw) => {
  const m = /^pts running (.+)$/.exec(raw);
  if (!m) return null;
  const cmd = m[1];
  const text = cmd === "non-shell" ? "终端在跑非 shell 进程" : `终端在跑 ${cmd}`;
  return { kind: "hit", text, raw, matched: true };
};

const matchDetached: Match = (raw) => {
  const m = /^detached workload: cpu=(\d+)% rss=(\d+)MiB$/.exec(raw);
  if (!m) return null;
  return {
    kind: "hit",
    text: `后台有用户进程在跑(CPU ${m[1]}%,内存 ${m[2]} MiB)`,
    raw,
    matched: true,
  };
};

const matchTmux: Match = (raw) => {
  const m = /^(\d+) tmux\/screen session\(s\) active$/.exec(raw);
  if (!m) return null;
  return {
    kind: "hit",
    text: `${m[1]} 个 tmux/screen 会话活跃`,
    raw,
    matched: true,
  };
};

// —— load 类 matcher ——

type LoadState = "BUSY" | "OCCUPIED" | "IDLE_R" | "FREE";

function loadTriggerText(
  state: LoadState,
  load: string,
  thr: string,
  factor: string,
  nproc: string,
): string {
  const loadFmt = fmtNum(load);
  const thrExpr = `${fmtNum(thr)}(= ${fmtNum(factor)} × ${nproc} 核)`;
  switch (state) {
    case "BUSY":
      return `5 分钟平均负载 ${loadFmt},已超过繁忙阈值 ${thrExpr}`;
    case "OCCUPIED":
      return `检测到有人在用,5 分钟平均负载 ${loadFmt} 未到繁忙阈值 ${thrExpr}`;
    case "IDLE_R":
      return `5 分钟平均负载 ${loadFmt},超过繁忙阈值 ${thrExpr}`;
    case "FREE":
      return `5 分钟平均负载 ${loadFmt},低于繁忙阈值 ${thrExpr}`;
  }
}

// load_5m=3.20 ≥ max(4.0,0.1×32)=4.0 → BUSY
// captures: [load, op, busy_min(ignored), factor, nproc, thr, state]
const matchLoadFull: Match = (raw) => {
  const m = /^load_5m=([\d.]+) ([≥<]) max\(([\d.]+),([\d.]+)×(\d+)\)=([\d.]+) → (BUSY|OCCUPIED|IDLE_R|FREE)$/.exec(raw);
  if (!m) return null;
  const [, load, , , factor, nproc, thr, stateStr] = m;
  const state = stateStr as LoadState;
  return {
    kind: "result",
    text: raw,
    raw,
    matched: true,
    state,
    stateLabel: STATE_INFO[state].label,
    headline: STATE_HEADLINE[state],
    trigger: loadTriggerText(state, load, thr, factor, nproc),
  };
};

// load_ratio=0.85 thr=0.1 → BUSY
const matchLoadRatio: Match = (raw) => {
  const m = /^load_ratio=([\d.]+) thr=([\d.]+) → (BUSY|OCCUPIED|IDLE_R|FREE)$/.exec(raw);
  if (!m) return null;
  const [, ratio, thr, stateStr] = m;
  const state = stateStr as LoadState;
  const isHigh = state === "BUSY" || state === "IDLE_R";
  const ratioFmt = fmtNum(ratio);
  const thrFmt = fmtNum(thr);
  const trigger = isHigh
    ? `负载比例 ${ratioFmt},已超过繁忙阈值 ${thrFmt}`
    : `负载比例 ${ratioFmt},低于繁忙阈值 ${thrFmt}`;
  return {
    kind: "result",
    text: raw,
    raw,
    matched: true,
    state,
    stateLabel: STATE_INFO[state].label,
    headline: STATE_HEADLINE[state],
    trigger,
  };
};

const MATCHERS: Array<(raw: string) => TranslatedReason | null> = [
  matchStale,
  matchSshUnreachable,
  matchNoSignals,
  matchActivePts,
  matchTreatedNoOne,
  matchPtsRunning,
  matchDetached,
  matchTmux,
  matchLoadFull,   // Task 2
  matchLoadRatio,  // Task 2
];

export function translateReason(raw: string): TranslatedReason {
  for (const match of MATCHERS) {
    const hit = match(raw);
    if (hit) return hit;
  }
  // fallback
  const kind = fallbackKind(raw);
  if (kind === "result") {
    const state = extractTrailingState(raw);
    if (state) {
      return {
        kind: "result",
        text: raw,
        raw,
        matched: false,
        state,
        stateLabel: STATE_INFO[state].label,
        headline: STATE_HEADLINE[state],
        trigger: raw,
      };
    }
  }
  return { kind: kind === "result" ? "hit" : kind, text: raw, raw, matched: false };
}
