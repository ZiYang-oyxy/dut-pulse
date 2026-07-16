import { describe, expect, it } from "vitest";
import { bucketReservations } from "./bucketReservation";
import type { OverlayEntry } from "../types";

// now 固定为一个整点，便于推算桶边界。
// 24h 窗口:bucket_sec=3600,end(idx) = now - (total-1-idx)*3600s。
const NOW_MS = 1_784_000_000 * 1000; // 任意基准

function entry(startTs: number, endTs: number, label = "alice", detail = "job"): OverlayEntry {
  return { start_ts: startTs, end_ts: endTs, label, detail };
}

describe("bucketReservations", () => {
  it("空 entries → 空 map", () => {
    const m = bucketReservations([], "24h", 24, NOW_MS);
    expect(m.size).toBe(0);
  });

  it("覆盖最后一个桶(结束于 now)的 entry 命中该桶", () => {
    const total = 24;
    const nowSec = NOW_MS / 1000;
    // 最后一桶 [now-3600, now)
    const e = entry(nowSec - 1800, nowSec - 600);
    const m = bucketReservations([e], "24h", total, NOW_MS);
    expect(m.has(total - 1)).toBe(true);
    expect(m.get(total - 1)).toHaveLength(1);
    expect(m.get(total - 1)![0].label).toBe("alice");
  });

  it("跨多个桶的 entry 命中所有相交桶", () => {
    const total = 24;
    const nowSec = NOW_MS / 1000;
    // 覆盖最后 3 小时 → 命中桶 21,22,23
    const e = entry(nowSec - 3 * 3600, nowSec);
    const m = bucketReservations([e], "24h", total, NOW_MS);
    expect([...m.keys()].sort((a, b) => a - b)).toEqual([21, 22, 23]);
  });

  it("完全落在窗口之外(过去)的 entry 不命中任何桶", () => {
    const total = 24;
    const nowSec = NOW_MS / 1000;
    // 窗口起点 = now - 24*3600;此 entry 在更早之前
    const e = entry(nowSec - 30 * 3600, nowSec - 25 * 3600);
    const m = bucketReservations([e], "24h", total, NOW_MS);
    expect(m.size).toBe(0);
  });

  it("完全落在窗口之外(未来)的 entry 不命中任何桶", () => {
    const total = 24;
    const nowSec = NOW_MS / 1000;
    const e = entry(nowSec + 3600, nowSec + 7200);
    const m = bucketReservations([e], "24h", total, NOW_MS);
    expect(m.size).toBe(0);
  });

  it("边界相接不算相交(entryEnd == bucketStart)", () => {
    const total = 24;
    const nowSec = NOW_MS / 1000;
    // 最后一桶 start = now-3600;entry 结束正好等于该 start → 不命中最后一桶
    const e = entry(nowSec - 5400, nowSec - 3600);
    const m = bucketReservations([e], "24h", total, NOW_MS);
    expect(m.has(total - 1)).toBe(false);
    expect(m.has(total - 2)).toBe(true); // 命中倒数第二桶
  });

  it("多个 entry 命中同一桶时按 start 排序累积", () => {
    const total = 24;
    const nowSec = NOW_MS / 1000;
    const e1 = entry(nowSec - 3000, nowSec - 2000, "bob");
    const e2 = entry(nowSec - 1500, nowSec - 500, "alice");
    const m = bucketReservations([e1, e2], "24h", total, NOW_MS);
    const last = m.get(total - 1)!;
    expect(last).toHaveLength(2);
    expect(last.map((e) => e.label)).toEqual(["bob", "alice"]);
  });

  it("30d 天粒度桶(bucket_sec=86400)也能正确映射", () => {
    const total = 30;
    const nowSec = NOW_MS / 1000;
    // 覆盖最后一天
    const e = entry(nowSec - 43200, nowSec);
    const m = bucketReservations([e], "30d", total, NOW_MS);
    expect(m.has(total - 1)).toBe(true);
  });

  it("忽略非法 entry(end<=start)", () => {
    const total = 24;
    const nowSec = NOW_MS / 1000;
    const bad = entry(nowSec - 600, nowSec - 1800);
    const m = bucketReservations([bad], "24h", total, NOW_MS);
    expect(m.size).toBe(0);
  });
});
