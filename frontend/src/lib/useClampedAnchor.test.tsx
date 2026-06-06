import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render } from "@testing-library/react";
import { useClampedAnchor, type ClampPrefer } from "./useClampedAnchor";

// jsdom 默认 offset/client 全部 0,在 hook layout effect 里量浮层尺寸时,
// 必须用 spy 把 offsetWidth/offsetHeight 灌进去,再设视口大小。
function stubLayout({
  vw,
  vh,
  popW,
  popH,
}: {
  vw: number;
  vh: number;
  popW: number;
  popH: number;
}) {
  Object.defineProperty(document.documentElement, "clientWidth", {
    value: vw,
    configurable: true,
  });
  Object.defineProperty(document.documentElement, "clientHeight", {
    value: vh,
    configurable: true,
  });
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(popW);
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(popH);
}

function rect(left: number, top: number, w = 24, h = 16): DOMRect {
  return {
    x: left,
    y: top,
    left,
    top,
    width: w,
    height: h,
    right: left + w,
    bottom: top + h,
    toJSON() {
      return this;
    },
  } as DOMRect;
}

// 真渲染:让 hook 拿到挂载的节点,layout effect 才能量到 offsetWidth/Height。
interface ProbeProps {
  anchor: DOMRect | null;
  prefer: ClampPrefer;
  capture: (style: React.CSSProperties, flipped: boolean) => void;
}

function Probe({ anchor, prefer, capture }: ProbeProps) {
  const { ref, style, flipped } = useClampedAnchor<HTMLDivElement>(anchor, prefer);
  capture(style, flipped);
  return <div ref={ref} data-testid="probe" style={style} />;
}

function probe(anchor: DOMRect | null, prefer: ClampPrefer) {
  let captured: { style: React.CSSProperties; flipped: boolean } = {
    style: {},
    flipped: false,
  };
  render(
    <Probe
      anchor={anchor}
      prefer={prefer}
      capture={(style, flipped) => {
        captured = { style, flipped };
      }}
    />,
  );
  return captured;
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("useClampedAnchor", () => {
  beforeEach(() => {
    stubLayout({ vw: 800, vh: 600, popW: 320, popH: 200 });
  });

  it("anchor 为 null 时 visibility=hidden", () => {
    const r = probe(null, { side: "bottom", align: "start" });
    expect(r.style.position).toBe("fixed");
    expect(r.style.visibility).toBe("hidden");
  });

  it("正常空间:align=start, side=bottom 落在锚点正下方", () => {
    const r = probe(rect(100, 100), { side: "bottom", align: "start" });
    expect(r.style.left).toBe(100);
    expect(r.style.top).toBe(100 + 16 + 8);
    expect(r.flipped).toBe(false);
  });

  it("右侧贴边:align=start 但锚点过靠右时 left 被夹回 vw - popW - margin", () => {
    const r = probe(rect(700, 50), { side: "bottom", align: "start" });
    expect(r.style.left).toBe(800 - 320 - 8);
  });

  it("左侧贴边:align=end 但锚点过靠左时 left 被夹到 margin", () => {
    const r = probe(rect(10, 50), { side: "bottom", align: "end" });
    expect(r.style.left).toBe(8);
  });

  it("顶部空间不够:side=top 翻转到下方", () => {
    const r = probe(rect(400, 10), { side: "top", align: "center" });
    expect(r.flipped).toBe(true);
    expect(r.style.top).toBe(10 + 16 + 8);
  });

  it("底部空间不够:side=bottom 翻转到上方", () => {
    const r = probe(rect(100, 590), { side: "bottom", align: "start" });
    expect(r.flipped).toBe(true);
    expect(r.style.top).toBe(590 - 8 - 200);
  });

  it("center 对齐:横向居中", () => {
    const r = probe(rect(400, 300), { side: "top", align: "center" });
    // 锚点中心 412, popW=320 → left = 252
    expect(r.style.left).toBe(412 - 160);
  });
});
