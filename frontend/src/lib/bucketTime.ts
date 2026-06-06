import type { Window } from "../types";

/**
 * 各窗口的单桶时长（秒）—— 与后端 `backend/api/heatmap.py` 的 `WINDOW_SPECS`
 * 第二元保持一致。前端只需 bucket_sec；桶总数由实际数组长度给出（避免与
 * 后端桶数硬编码耦合）。
 *
 *   24h → 24 桶 × 1h
 *   7d  → 84 桶 × 2h
 *   30d → 30 桶 × 1d
 */
export const WINDOW_BUCKET_SEC: Record<Window, number> = {
  "24h": 3600,
  "7d": 7200,
  "30d": 86400,
};

const pad2 = (n: number) => n.toString().padStart(2, "0");
const md = (d: Date) => `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
const hh00 = (d: Date) => `${pad2(d.getHours())}:00`;

/**
 * 桶索引 → 人类可读时间段文案。
 *
 * 热力数组约定（与后端一致）：左=最旧、右=最新；最右桶（idx=totalBuckets-1）
 * 结束于 `now`。第 idx 桶覆盖 [start, end)：
 *   end   = now - (totalBuckets - 1 - idx) * bucketMs
 *   start = end - bucketMs
 *
 * - 小时粒度（24h / 7d，bucket_sec=3600）：`MM-DD HH:00–HH:00`
 * - 天粒度（30d，bucket_sec=86400）：`MM-DD`（以 start 所在日标注）
 *
 * @param win          当前窗口
 * @param totalBuckets 该热力条的桶总数（= 数组长度）
 * @param idx          原始桶索引（Heatbar 已裁前导 NONE，调用方需传 i+skipped）
 * @param now          基准毫秒时间，默认 Date.now()（注入便于测试）
 */
export function formatBucketRange(
  win: Window,
  totalBuckets: number,
  idx: number,
  now: number = Date.now(),
): string {
  const bucketMs = (WINDOW_BUCKET_SEC[win] ?? 3600) * 1000;
  const end = now - (totalBuckets - 1 - idx) * bucketMs;
  const start = end - bucketMs;
  const startDate = new Date(start);
  const endDate = new Date(end);

  // 天粒度：单日标注
  if (bucketMs >= 86400 * 1000) {
    return md(startDate);
  }

  // 小时粒度：MM-DD HH:00–HH:00；跨天时给结束端补日期前缀
  const sameDay =
    startDate.getMonth() === endDate.getMonth() &&
    startDate.getDate() === endDate.getDate();
  const endStr = sameDay ? hh00(endDate) : `${md(endDate)} ${hh00(endDate)}`;
  return `${md(startDate)} ${hh00(startDate)}–${endStr}`;
}
