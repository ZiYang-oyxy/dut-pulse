/**
 * CPU / 内存 / 磁盘百分比的阈值染色(P1-6)。
 *
 * 视觉契约:仅染色,不加进度条。OK 不染(默认 fg),WARN 用 occupied 橙、DANGER 用
 * busy 红——复用 state token,与状态徽章配色一致,无需新增设计 token。null 一律
 * 'ok'(免视觉噪音,UNREACH/无数据已显示 `—`)。
 *
 * 阈值差异化原因:
 * - DISK 偏严(80/90):系统盘满直接卡 SSH/登录,运维不可恢复
 * - MEM   (80/92):swap 临界,OOM-kill 还能自救
 * - CPU   (70/90):90% 持续即排队
 *
 * 接口预留 opts 参数,未来对接 /api/settings 把阈值抬成可配置时无需改调用方。
 */

export type Level = "ok" | "warn" | "danger";

export interface ThresholdOpts {
  warn: number;
  danger: number;
}

const CPU_T: ThresholdOpts = { warn: 70, danger: 90 };
const MEM_T: ThresholdOpts = { warn: 80, danger: 92 };
const DISK_T: ThresholdOpts = { warn: 80, danger: 90 };

function level(p: number | null | undefined, t: ThresholdOpts): Level {
  if (p == null || !isFinite(p)) return "ok";
  if (p >= t.danger) return "danger";
  if (p >= t.warn) return "warn";
  return "ok";
}

export function cpuLevel(p: number | null | undefined, opts: ThresholdOpts = CPU_T): Level {
  return level(p, opts);
}

export function memLevel(p: number | null | undefined, opts: ThresholdOpts = MEM_T): Level {
  return level(p, opts);
}

export function diskLevel(p: number | null | undefined, opts: ThresholdOpts = DISK_T): Level {
  return level(p, opts);
}

/**
 * Level → Tailwind 文字色 class。
 * - ok:沿用调用方的默认颜色(返回空串),由外层决定 text-fg / text-fg-subtle
 * - warn:橙(text-state-occupied)
 * - danger:红(text-state-busy),并加 font-semibold 增强扫视性
 */
export function levelTextClass(lv: Level): string {
  if (lv === "danger") return "text-state-busy font-semibold";
  if (lv === "warn") return "text-state-occupied";
  return "";
}
