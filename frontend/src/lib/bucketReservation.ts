import type { OverlayEntry, Window } from "../types";
import { WINDOW_BUCKET_SEC } from "./bucketTime";

/**
 * 把 overlay 预约区间映射到活跃热力条的桶索引上。
 *
 * 与 `formatBucketRange` 采用同一套桶时间约定(左=最旧、右=最新,最右桶结束于 now):
 *   end(idx)   = now - (totalBuckets - 1 - idx) * bucketMs
 *   start(idx) = end(idx) - bucketMs
 *
 * 桶 [start, end) 与预约 [start_ts, end_ts) 相交(半开区间,边界相接不算)时,
 * 该桶记一条预约。落在窗口之外的预约自然不命中任何桶。
 *
 * 返回 Map<桶索引, 命中该桶的 entries[]>;entries 按 start_ts 升序,
 * 便于 tooltip 稳定展示。仅含至少被一条预约覆盖的桶。
 *
 * @param entries      overlay.entries(未来会补历史数据,此处不区分过去/未来)
 * @param win          当前窗口(决定 bucket_sec)
 * @param totalBuckets 活跃热力条桶总数(= heatmap 数组长度)
 * @param now          基准毫秒时间,默认 Date.now()(注入便于测试)
 */
export function bucketReservations(
  entries: OverlayEntry[],
  win: Window,
  totalBuckets: number,
  now: number = Date.now(),
): Map<number, OverlayEntry[]> {
  const out = new Map<number, OverlayEntry[]>();
  if (totalBuckets <= 0 || entries.length === 0) return out;

  const bucketMs = (WINDOW_BUCKET_SEC[win] ?? 3600) * 1000;
  const windowStart = now - totalBuckets * bucketMs; // = start(0)

  // 按 start_ts 升序处理,保证同桶内 entries 稳定有序。
  const sorted = [...entries].sort((a, b) => a.start_ts - b.start_ts);

  for (const e of sorted) {
    const startMs = e.start_ts * 1000;
    const endMs = e.end_ts * 1000;
    if (endMs <= startMs) continue; // 非法/零长区间

    // 只考虑与整个窗口相交的部分,再定位起止桶。
    const from = Math.max(startMs, windowStart);
    const to = Math.min(endMs, now);
    if (to <= from) continue;

    // 桶 idx 覆盖 [windowStart + idx*bucketMs, windowStart + (idx+1)*bucketMs)。
    let firstIdx = Math.floor((from - windowStart) / bucketMs);
    // to 落在桶边界上时,该桶不被 [.., to) 覆盖(半开),故用 ceil-1。
    let lastIdx = Math.ceil((to - windowStart) / bucketMs) - 1;
    if (firstIdx < 0) firstIdx = 0;
    if (lastIdx > totalBuckets - 1) lastIdx = totalBuckets - 1;

    for (let idx = firstIdx; idx <= lastIdx; idx++) {
      const arr = out.get(idx);
      if (arr) arr.push(e);
      else out.set(idx, [e]);
    }
  }

  return out;
}
