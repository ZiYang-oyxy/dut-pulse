import type { State } from "../types";

const BG: Record<State, string> = {
  BUSY: "bg-state-busy",
  OCCUPIED: "bg-state-occupied",
  IDLE_R: "bg-state-idle",
  FREE: "bg-state-free",
  UNREACH: "bg-state-unreach",
  AUTHFAIL: "bg-state-authfail",
};

const TEXT: Record<State, string> = {
  BUSY: "text-state-busy",
  OCCUPIED: "text-state-occupied",
  IDLE_R: "text-state-idle",
  FREE: "text-state-free",
  UNREACH: "text-state-unreach",
  AUTHFAIL: "text-state-authfail",
};

export interface StateInfo {
  label: string;
  desc: string;
}

export const STATE_INFO: Record<State, StateInfo> = {
  BUSY: { label: "占用", desc: "有人在用,且负载高——别碰" },
  OCCUPIED: { label: "在用", desc: "有人在用,但负载不高" },
  IDLE_R: { label: "空跑", desc: "没人用却负载高,疑似系统任务(cron/apt)在空耗" },
  FREE: { label: "空闲", desc: "没人用、负载低——可以借" },
  UNREACH: { label: "失联", desc: "SSH 连不上 / 超时 / 无信号" },
  AUTHFAIL: { label: "拒登", desc: "SSH 通但登录被拒(密钥/账号问题)" },
};

export const STALE_INFO: StateInfo = {
  label: "沉寂",
  desc: "距上次登录超过设定天数(叠加标记,非独立状态)",
};

// 新增:badge / heatbar 用的细粒度类
const BADGE_BG: Record<State, string> = {
  BUSY: "bg-[rgba(244,63,94,.14)]",
  OCCUPIED: "bg-[rgba(249,115,22,.14)]",
  IDLE_R: "bg-[rgba(56,189,248,.14)]",
  FREE: "bg-[rgba(16,185,129,.14)]",
  UNREACH: "bg-transparent",
  AUTHFAIL: "bg-[rgba(167,139,250,.14)]",
};

const BADGE_BORDER: Record<State, string> = {
  BUSY: "border border-[rgba(244,63,94,.30)]",
  OCCUPIED: "border border-[rgba(249,115,22,.30)]",
  IDLE_R: "border border-[rgba(56,189,248,.30)]",
  FREE: "border border-[rgba(16,185,129,.30)]",
  UNREACH: "border border-dashed border-state-stale",
  AUTHFAIL: "border border-[rgba(167,139,250,.30)]",
};

const BADGE_FG: Record<State, string> = {
  BUSY: "text-rose-300",
  OCCUPIED: "text-orange-300",
  IDLE_R: "text-sky-300",
  FREE: "text-emerald-300",
  UNREACH: "text-fg-muted",
  AUTHFAIL: "text-violet-300",
};

const DOT: Record<State, string> = {
  BUSY: "bg-state-busy",
  OCCUPIED: "bg-state-occupied",
  IDLE_R: "bg-state-idle",
  FREE: "bg-state-free",
  UNREACH: "bg-state-unreach",
  AUTHFAIL: "bg-state-authfail",
};

export const PRIORITY: State[] = ["BUSY", "IDLE_R", "OCCUPIED", "FREE", "AUTHFAIL", "UNREACH"];

export function stateBg(s: State): string { return BG[s]; }
export function stateText(s: State): string { return TEXT[s]; }
export function stateLabel(s: State): string { return STATE_INFO[s].label; }

export function stateBadgeBg(s: State): string { return BADGE_BG[s]; }
export function stateBadgeBorder(s: State): string { return BADGE_BORDER[s]; }
export function stateBadgeFg(s: State): string { return BADGE_FG[s]; }
export function stateDot(s: State): string { return DOT[s]; }

export function bucketBg(bucket: string): string {
  if (bucket === "NONE") return "bg-border";
  return BG[bucket as State] ?? "bg-border";
}

export function staleClass(stale: boolean): string {
  return stale ? "border border-dashed border-state-stale" : "";
}

/**
 * 空置率连续着色 — 红(低空置)→黄→绿(高空置)。
 * 面向"找空闲机跑测试"的用户:空置率越高越绿(越容易借到机器)。
 * rate ∈ [0,1];色相线性插值 0→130(红→绿),返回行内 style 用的 hsl 字符串。
 */
export function vacancyColor(rate: number): string {
  const r = Math.max(0, Math.min(1, rate));
  const hue = r * 130; // 0=红, 65≈黄绿, 130=绿
  return `hsl(${hue.toFixed(0)} 70% 48%)`;
}

/**
 * 登录频次热力色深 — 单色红(busy #FF5577),log1p 归一化透明度。
 *
 * 两种使用模式:
 *   - 列表(HostTable / FreqBar): max 传全局桶峰值, applyFloor=true(默认) →
 *     HEAT_FLOOR=5 兜底,跨机色深可比、单次登录不会被拉满。
 *   - 单机(详情页 StateTimeline): max 传该机自身桶峰值, applyFloor=false →
 *     "该机峰值=满深"语义,突出本机最频繁时段。log1p 仍生效,长尾不会把其它桶压成最浅。
 *
 * count=0 → 透明(呈底色);非零 count alpha ∈ [0.15, 1.0]。
 */
const HEAT_FLOOR = 5;

export function loginHeatColor(count: number, max: number, applyFloor = true): string {
  if (count <= 0) return "transparent";
  const m = applyFloor ? Math.max(HEAT_FLOOR, max, count) : Math.max(1, max, count);
  const alpha = 0.15 + 0.85 * (Math.log1p(count) / Math.log1p(m));
  return `rgba(255, 85, 119, ${alpha.toFixed(3)})`;
}

/**
 * 重启次数色深 — 单色蓝(#3B82F6),与 loginHeatColor 镜像。
 */
export function rebootHeatColor(count: number, max: number, applyFloor = true): string {
  if (count <= 0) return "transparent";
  const m = applyFloor ? Math.max(HEAT_FLOOR, max, count) : Math.max(1, max, count);
  const alpha = 0.15 + 0.85 * (Math.log1p(count) / Math.log1p(m));
  return `rgba(59, 130, 246, ${alpha.toFixed(3)})`;
}
