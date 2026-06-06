import { describe, expect, it } from "vitest";
import { formatDuration, formatLoad, formatPct, formatPercent, formatRelative } from "./format";

describe("formatDuration", () => {
  it("handles seconds / minutes / hours / days", () => {
    expect(formatDuration(0)).toBe("0s");
    expect(formatDuration(59)).toBe("59s");
    expect(formatDuration(60)).toBe("1m");
    expect(formatDuration(125)).toBe("2m");
    expect(formatDuration(3600)).toBe("1h");
    expect(formatDuration(3700)).toBe("1h 1m");
    expect(formatDuration(2 * 86400 + 3600)).toBe("2d 1h");
    expect(formatDuration(null)).toBe("—");
  });
});

describe("formatRelative", () => {
  it("renders past intervals", () => {
    const now = 1_700_000_000;
    expect(formatRelative(now - 2, now)).toBe("just now");
    expect(formatRelative(now - 30, now)).toBe("30s ago");
    expect(formatRelative(now - 7200, now)).toBe("2h ago");
    expect(formatRelative(null, now)).toBe("—");
  });
});

describe("formatPct", () => {
  // 比例语义(0..1):用于 vacancy_rate,会 ×100。
  it("treats input as a 0..1 ratio", () => {
    expect(formatPct(0.123)).toBe("12%");
    expect(formatPct(0.8)).toBe("80%");
    expect(formatPct(null)).toBe("—");
  });
});

describe("formatPercent", () => {
  // 百分数语义(0..100):用于 cpu/mem/disk,绝不 ×100。
  it("treats input as an already-0..100 percentage", () => {
    expect(formatPercent(93)).toBe("93%");
    expect(formatPercent(0)).toBe("0%");
    expect(formatPercent(100)).toBe("100%");
    expect(formatPercent(null)).toBe("—");
  });
  // 回归:≤1 的真实百分数不得被放大 100 倍(原 formatPct bug 现场)。
  it("does NOT inflate small percentages (≤1)", () => {
    expect(formatPercent(0.2)).toBe("0%"); // cpu 0.2% → 0%, 曾错显 20%
    expect(formatPercent(0.4)).toBe("0%"); // mem 0.4% → 0%, 曾错显 40%
    expect(formatPercent(0.66)).toBe("1%"); // mem 0.66% → 1%, 曾错显 66%
    expect(formatPercent(1)).toBe("1%"); // disk 1% → 1%, 曾错显 100%
  });
});

describe("formatLoad", () => {
  it("two decimals", () => {
    expect(formatLoad(0.05)).toBe("0.05");
    expect(formatLoad(23)).toBe("23.00");
    expect(formatLoad(null)).toBe("—");
  });
});
