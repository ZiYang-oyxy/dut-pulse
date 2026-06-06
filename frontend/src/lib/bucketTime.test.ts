import { formatBucketRange } from "./bucketTime";

// 固定基准时间：2026-06-05 15:00:00 本地时间。
// 用 Date 构造避免时区漂移导致断言依赖运行环境（断言只比对相对结构）。
const NOW = new Date(2026, 5, 5, 15, 0, 0).getTime(); // 月份 0-based → 5 = 六月

describe("formatBucketRange", () => {
  describe("24h 窗口（24 桶 × 1h）", () => {
    it("最右桶（最新）覆盖 [now-1h, now] → 14:00–15:00", () => {
      expect(formatBucketRange("24h", 24, 23, NOW)).toBe("06-05 14:00–15:00");
    });

    it("中间桶按整点推算", () => {
      // idx=22 → start = now - 2h = 13:00, end = 14:00
      expect(formatBucketRange("24h", 24, 22, NOW)).toBe("06-05 13:00–14:00");
    });

    it("最左桶（最旧）跨入前一天", () => {
      // idx=0 → start = now - 24h = 前一天 15:00, end = 16:00
      expect(formatBucketRange("24h", 24, 0, NOW)).toBe("06-04 15:00–16:00");
    });
  });

  describe("7d 窗口（84 桶 × 2h）", () => {
    it("最右桶覆盖最近 2 小时", () => {
      expect(formatBucketRange("7d", 84, 83, NOW)).toBe("06-05 13:00–15:00");
    });
  });

  describe("30d 窗口（30 桶 × 1d，天粒度）", () => {
    // 天粒度桶以 start 所在日标注（代表“从那天 15:00 起的 24h”）。
    it("最右桶 start 落在前一天 → 06-04", () => {
      // idx=29 → start = now - 1d = 06-04 15:00
      expect(formatBucketRange("30d", 30, 29, NOW)).toBe("06-04");
    });

    it("往前第 n 桶按天回推", () => {
      // idx=27 → start = now - 3d = 06-02 15:00
      expect(formatBucketRange("30d", 30, 27, NOW)).toBe("06-02");
    });
  });
});
