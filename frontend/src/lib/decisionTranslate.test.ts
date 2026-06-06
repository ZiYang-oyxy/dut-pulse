import { describe, it, expect } from "vitest";
import { translateReason } from "./decisionTranslate";

describe("translateReason — fallback / heuristics", () => {
  it("returns matched=false and raw text for unknown input", () => {
    const r = translateReason("weird new format X-42");
    expect(r.matched).toBe(false);
    expect(r.text).toBe("weird new format X-42");
    expect(r.kind).toBe("hit");
  });

  it("classifies miss-style fallbacks", () => {
    expect(translateReason("ssh unreachable but in some new way").kind).toBe("miss");
    expect(translateReason("treated as no one in new format").kind).toBe("miss");
    expect(translateReason("→ STALE in some weird shape").kind).toBe("miss");
  });

  it("handles unknown reason that ends with → STATE", () => {
    const r = translateReason("fancy new reason → BUSY");
    expect(r.kind).toBe("result");
    expect(r.matched).toBe(false);
    if (r.kind === "result") {
      expect(r.stateLabel).toBe("占用"); // 从 STATE_INFO 兜底
      expect(r.headline).toBe("有人正在跑高负载");
    }
  });
});

describe("translateReason — STALE / UNREACH / signals", () => {
  it("translates STALE", () => {
    const r = translateReason("no login for 9d ≥ 7d → STALE");
    expect(r.kind).toBe("result");
    expect(r.matched).toBe(true);
    if (r.kind === "result") {
      expect(r.state).toBe("UNREACH"); // STALE 不是独立 state,沿用 host.state
      // STALE 是叠加标记,这里用 stateLabel 显式给"沉寂"
      expect(r.stateLabel).toBe("沉寂");
      expect(r.headline).toBe("长期无人登录");
      expect(r.trigger).toBe("已 9 天无人登录,超过沉寂阈值 7 天");
    }
  });

  it("translates ssh unreachable", () => {
    const r = translateReason("ssh unreachable → UNREACH");
    expect(r.matched).toBe(true);
    expect(r.kind).toBe("result");
    if (r.kind === "result") {
      expect(r.stateLabel).toBe("失联");
      expect(r.headline).toBe("SSH 无法连接");
      expect(r.trigger).toBe("采集时 SSH 不可达,后续判定全部跳过");
    }
  });

  it("translates no usable signals", () => {
    const r = translateReason("no usable signals → UNREACH");
    expect(r.matched).toBe(true);
    expect(r.kind).toBe("result");
    if (r.kind === "result") {
      expect(r.headline).toBe("信号不足");
      expect(r.trigger).toBe("负载、登录都没采到,无法判定");
    }
  });

  it("translates active pts users (hit)", () => {
    const r = translateReason("2 active pts user(s); min_idle=30s ≤ 30m");
    expect(r.kind).toBe("hit");
    expect(r.matched).toBe(true);
    expect(r.text).toBe("2 个用户登录中(最短闲置 30 秒,在 30 分钟阈值内)");
  });

  it("translates treated as no one (miss)", () => {
    const r = translateReason("1 pts user(s) but min_idle=2400s > 30m → treated as no one");
    expect(r.kind).toBe("miss");
    expect(r.text).toBe("1 个用户登录但最短闲置 2400 秒超过 30 分钟,视为无人");
  });

  it("translates pts running cmd", () => {
    expect(translateReason("pts running vim").text).toBe("终端在跑 vim");
    expect(translateReason("pts running non-shell").text).toBe("终端在跑非 shell 进程");
  });

  it("translates detached workload", () => {
    const r = translateReason("detached workload: cpu=85% rss=2048MiB");
    expect(r.text).toBe("后台有用户进程在跑(CPU 85%,内存 2048 MiB)");
  });

  it("translates tmux/screen", () => {
    const r = translateReason("2 tmux/screen session(s) active");
    expect(r.text).toBe("2 个 tmux/screen 会话活跃");
  });
});

describe("translateReason — load decisions", () => {
  it("translates BUSY (≥ max)", () => {
    const r = translateReason("load_5m=3.20 ≥ max(4.0,0.1×32)=4.0 → BUSY");
    expect(r.matched).toBe(true);
    expect(r.kind).toBe("result");
    if (r.kind === "result") {
      expect(r.state).toBe("BUSY");
      expect(r.stateLabel).toBe("占用");
      expect(r.headline).toBe("有人正在跑高负载");
      expect(r.trigger).toBe("5 分钟平均负载 3.2,已超过繁忙阈值 4(= 0.1 × 32 核)");
    }
  });

  it("translates OCCUPIED (< max)", () => {
    const r = translateReason("load_5m=0.50 < max(4.0,0.1×32)=4.0 → OCCUPIED");
    expect(r.matched).toBe(true);
    expect(r.kind).toBe("result");
    if (r.kind === "result") {
      expect(r.state).toBe("OCCUPIED");
      expect(r.stateLabel).toBe("在用");
      expect(r.headline).toBe("有人在用但负载不高");
      expect(r.trigger).toBe("检测到有人在用,5 分钟平均负载 0.5 未到繁忙阈值 4(= 0.1 × 32 核)");
    }
  });

  it("translates IDLE_R (≥ max)", () => {
    const r = translateReason("load_5m=5.20 ≥ max(4.0,0.1×32)=4.0 → IDLE_R");
    expect(r.matched).toBe(true);
    expect(r.kind).toBe("result");
    if (r.kind === "result") {
      expect(r.state).toBe("IDLE_R");
      expect(r.stateLabel).toBe("空跑");
      expect(r.headline).toBe("没人用但负载在跑");
      expect(r.trigger).toBe("5 分钟平均负载 5.2,超过繁忙阈值 4(= 0.1 × 32 核)");
    }
  });

  it("translates FREE (< max)", () => {
    const r = translateReason("load_5m=0.05 < max(4.0,0.1×32)=4.0 → FREE");
    expect(r.matched).toBe(true);
    expect(r.kind).toBe("result");
    if (r.kind === "result") {
      expect(r.state).toBe("FREE");
      expect(r.stateLabel).toBe("空闲");
      expect(r.headline).toBe("没人用且负载低");
      expect(r.trigger).toBe("5 分钟平均负载 0.05,低于繁忙阈值 4(= 0.1 × 32 核)");
    }
  });

  it("translates ratio-only BUSY", () => {
    const r = translateReason("load_ratio=0.85 thr=0.1 → BUSY");
    expect(r.matched).toBe(true);
    expect(r.kind).toBe("result");
    if (r.kind === "result") {
      expect(r.state).toBe("BUSY");
      expect(r.trigger).toBe("负载比例 0.85,已超过繁忙阈值 0.1");
    }
  });

  it("normalises floating-point thresholds (0.1 × 192 = 19.20000…)", () => {
    const r = translateReason(
      "load_5m=0.89 < max(4.0,0.1×192)=19.200000000000003 → FREE",
    );
    expect(r.matched).toBe(true);
    if (r.kind === "result") {
      expect(r.trigger).toBe("5 分钟平均负载 0.89,低于繁忙阈值 19.2(= 0.1 × 192 核)");
    }
  });

  it("translates ratio-only FREE", () => {
    const r = translateReason("load_ratio=0.05 thr=0.1 → FREE");
    expect(r.matched).toBe(true);
    expect(r.kind).toBe("result");
    if (r.kind === "result") {
      expect(r.state).toBe("FREE");
      expect(r.trigger).toBe("负载比例 0.05,低于繁忙阈值 0.1");
    }
  });
});
