import { cpuLevel, memLevel, diskLevel, levelTextClass } from "./thresholds";

describe("阈值分级 (P1-6)", () => {
  describe("cpuLevel — warn=70, danger=90", () => {
    it("低于 warn → ok", () => {
      expect(cpuLevel(0)).toBe("ok");
      expect(cpuLevel(50)).toBe("ok");
      expect(cpuLevel(69.9)).toBe("ok");
    });
    it("跨入 warn 边界(包含 70)", () => {
      expect(cpuLevel(70)).toBe("warn");
      expect(cpuLevel(85)).toBe("warn");
      expect(cpuLevel(89.9)).toBe("warn");
    });
    it("跨入 danger 边界(包含 90)", () => {
      expect(cpuLevel(90)).toBe("danger");
      expect(cpuLevel(99.99)).toBe("danger");
      expect(cpuLevel(100)).toBe("danger");
    });
  });

  describe("memLevel — warn=80, danger=92", () => {
    it("低于 warn → ok", () => {
      expect(memLevel(79.9)).toBe("ok");
    });
    it("warn 边界", () => {
      expect(memLevel(80)).toBe("warn");
      expect(memLevel(91.9)).toBe("warn");
    });
    it("danger 边界", () => {
      expect(memLevel(92)).toBe("danger");
      expect(memLevel(100)).toBe("danger");
    });
  });

  describe("diskLevel — warn=80, danger=90 (偏严,系统盘满不可恢复)", () => {
    it("低于 warn → ok", () => {
      expect(diskLevel(79.9)).toBe("ok");
    });
    it("warn 边界", () => {
      expect(diskLevel(80)).toBe("warn");
      expect(diskLevel(85)).toBe("warn");
      expect(diskLevel(89.9)).toBe("warn");
    });
    it("danger 边界(报告里 host-06=97 / host-01=86)", () => {
      expect(diskLevel(97)).toBe("danger");
      expect(diskLevel(86)).toBe("warn");
      expect(diskLevel(73)).toBe("ok"); // host-04
    });
  });

  describe("null / NaN / undefined → ok(免视觉噪音)", () => {
    it("各维度 null", () => {
      expect(cpuLevel(null)).toBe("ok");
      expect(memLevel(null)).toBe("ok");
      expect(diskLevel(null)).toBe("ok");
    });
    it("undefined / NaN", () => {
      expect(cpuLevel(undefined)).toBe("ok");
      expect(memLevel(NaN)).toBe("ok");
    });
  });

  describe("opts 覆盖默认阈值(预留 /api/settings 接入)", () => {
    it("自定义阈值生效", () => {
      expect(cpuLevel(50, { warn: 30, danger: 60 })).toBe("warn");
      expect(cpuLevel(70, { warn: 30, danger: 60 })).toBe("danger");
    });
  });

  describe("levelTextClass", () => {
    it("ok 不染色(留给外层)", () => {
      expect(levelTextClass("ok")).toBe("");
    });
    it("warn 橙、danger 红 + 加粗", () => {
      expect(levelTextClass("warn")).toBe("text-state-occupied");
      expect(levelTextClass("danger")).toBe("text-state-busy font-semibold");
    });
  });
});
