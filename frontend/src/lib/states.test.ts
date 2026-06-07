import { describe, expect, it } from "vitest";
import { STALE_INFO, STATE_INFO, bucketBg, loginHeatColor, rebootHeatColor, stateBg, stateLabel, vacancyColor } from "./states";

function hueOf(hsl: string): number {
  return Number(hsl.match(/hsl\((\d+)/)![1]);
}
function alphaOf(rgba: string): number {
  return Number(rgba.match(/,\s*([\d.]+)\)$/)![1]);
}

describe("states", () => {
  it("maps BUSY/IDLE_R to correct bg classes", () => {
    expect(stateBg("BUSY")).toBe("bg-state-busy");
    expect(stateBg("IDLE_R")).toBe("bg-state-idle");
    expect(stateBg("FREE")).toBe("bg-state-free");
  });

  it("maps states to 2-char Chinese labels", () => {
    expect(stateLabel("BUSY")).toBe("占用");
    expect(stateLabel("OCCUPIED")).toBe("在用");
    expect(stateLabel("IDLE_R")).toBe("空跑");
    expect(stateLabel("FREE")).toBe("空闲");
    expect(stateLabel("UNREACH")).toBe("失联");
  });

  it("STATE_INFO covers all states with non-empty label/desc", () => {
    (["BUSY", "OCCUPIED", "IDLE_R", "FREE", "UNREACH"] as const).forEach((s) => {
      expect(STATE_INFO[s].label).toBeTruthy();
      expect(STATE_INFO[s].desc).toBeTruthy();
    });
    expect(STALE_INFO.label).toBe("沉寂");
  });

  it("bucketBg accepts NONE and unknown", () => {
    expect(bucketBg("NONE")).toBe("bg-border");
    expect(bucketBg("FREE")).toBe("bg-state-free");
    expect(bucketBg("WAT")).toBe("bg-border");
  });
});

describe("vacancyColor", () => {
  it("0 空置 → 红色端(hue≈0)，1 空置 → 绿色端(hue≈130)", () => {
    expect(hueOf(vacancyColor(0))).toBe(0);
    expect(hueOf(vacancyColor(1))).toBe(130);
  });

  it("随空置率单调升 hue(红→黄→绿)", () => {
    expect(hueOf(vacancyColor(0))).toBeLessThan(hueOf(vacancyColor(0.5)));
    expect(hueOf(vacancyColor(0.5))).toBeLessThan(hueOf(vacancyColor(1)));
  });

  it("越界 clamp 到 [0,1]", () => {
    expect(hueOf(vacancyColor(-1))).toBe(0);
    expect(hueOf(vacancyColor(2))).toBe(130);
  });
});

// 新语义:全局对数归一 + HEAT_FLOOR=5 兜底,跨机色深可比。
describe("loginHeatColor", () => {
  it("0 次 → 透明", () => {
    expect(loginHeatColor(0, 5)).toBe("transparent");
  });

  it("count 达到 globalMax(≥floor) → alpha≈1", () => {
    expect(alphaOf(loginHeatColor(20, 20))).toBeCloseTo(1, 2);
  });

  it("非零计数 alpha 随次数单调升 且 ≥ 0.15", () => {
    const low = alphaOf(loginHeatColor(1, 50));
    const high = alphaOf(loginHeatColor(40, 50));
    expect(low).toBeGreaterThanOrEqual(0.15);
    expect(high).toBeGreaterThan(low);
  });

  it("globalMax 极小时 floor 接管:1 次不会被拉满", () => {
    // 旧自归一行为下 alpha=1.0;新公式下 floor=5 → log2/log6 ≈ 0.387 → alpha ≈ 0.48
    const a = alphaOf(loginHeatColor(1, 1));
    expect(a).toBeLessThan(0.6);
    expect(a).toBeGreaterThanOrEqual(0.15);
  });

  it("跨机可比:同 globalMax 下 count 大者更深", () => {
    const lo = alphaOf(loginHeatColor(2, 30));
    const hi = alphaOf(loginHeatColor(20, 30));
    expect(hi).toBeGreaterThan(lo);
  });
});

describe("rebootHeatColor", () => {
  it("0 次 → 透明", () => {
    expect(rebootHeatColor(0, 5)).toBe("transparent");
  });

  it("count 达到 globalMax(≥floor) → alpha≈1", () => {
    expect(alphaOf(rebootHeatColor(20, 20))).toBeCloseTo(1, 2);
  });

  it("非零计数 alpha 随次数单调升 且 ≥ 0.15", () => {
    const low = alphaOf(rebootHeatColor(1, 50));
    const high = alphaOf(rebootHeatColor(40, 50));
    expect(low).toBeGreaterThanOrEqual(0.15);
    expect(high).toBeGreaterThan(low);
  });

  it("globalMax 极小时 floor 接管:1 次不会被拉满", () => {
    const a = alphaOf(rebootHeatColor(1, 1));
    expect(a).toBeLessThan(0.6);
    expect(a).toBeGreaterThanOrEqual(0.15);
  });
});
