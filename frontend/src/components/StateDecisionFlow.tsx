import type { State } from "../types";
import { STATE_INFO } from "../lib/states";

const STATE_VAR: Record<State, string> = {
  BUSY: "var(--state-busy)",
  OCCUPIED: "var(--state-occupied)",
  IDLE_R: "var(--state-idle)",
  FREE: "var(--state-free)",
  UNREACH: "var(--state-unreach)",
  AUTHFAIL: "var(--state-authfail)",
};

/* CSS 变量无法直接拼 16 进制 alpha，用 color-mix 生成半透明色 */
function mix(color: string, pct: number) {
  return `color-mix(in srgb, ${color} ${pct}%, transparent)`;
}

/* ── 坐标系：viewBox 760×500，整树水平居中 ── */
const VB_W = 760;
const VB_H = 500;

/* 节点中心点（x = 水平中心，y = 顶部基准行） */
const P = {
  authQ: { x: 380, y: 24 }, // 登录被拒?
  authfail: { x: 150, y: 128 }, // 拒登（叶）
  root: { x: 470, y: 128 }, // SSH 可达?
  q2: { x: 470, y: 220 }, // 有人在用?
  unreach: { x: 150, y: 330 }, // 失联（叶）
  qL: { x: 320, y: 330 }, // 负载高?（有人）
  qR: { x: 620, y: 330 }, // 负载高?（没人）
  busy: { x: 230, y: 452 },
  occ: { x: 410, y: 452 },
  idle: { x: 530, y: 452 },
  free: { x: 710, y: 452 },
} as const;

const STROKE = "var(--border-strong)";

/* 父→子正交折线：父底 → 中段竖 → 子顶。midY 为分叉横线高度 */
function elbow(from: { x: number; y: number }, to: { x: number; y: number }, midY: number) {
  return `M ${from.x} ${from.y} V ${midY} H ${to.x} V ${to.y}`;
}

/* 决策问题节点（用 foreignObject 嵌入，复用 Tailwind 样式） */
function QNode({ at, w, children }: { at: { x: number; y: number }; w: number; children: string }) {
  const h = 38;
  return (
    <foreignObject x={at.x - w / 2} y={at.y} width={w} height={h} overflow="visible">
      <div
        className="flex h-full items-center justify-center rounded-lg border border-border-strong
                   bg-surface-3 px-3 text-[13px] font-semibold whitespace-nowrap"
      >
        {children}
      </div>
    </foreignObject>
  );
}

/* 状态叶子 */
function Leaf({ at, w, state }: { at: { x: number; y: number }; w: number; state: State }) {
  const color = STATE_VAR[state];
  const glow = state === "BUSY" || state === "OCCUPIED" || state === "FREE";
  // 失联色(深灰)在暗底对比低，单独提高边框/底色透明度让胶囊清晰
  const dim = state === "UNREACH";
  const h = 34;
  return (
    <foreignObject x={at.x - w / 2} y={at.y} width={w} height={h} overflow="visible">
      <div
        className="flex h-full items-center justify-center gap-2 rounded-full px-3 text-[13px] font-bold"
        style={{
          color: dim ? "var(--fg-muted)" : color,
          border: `1px solid ${mix(color, dim ? 60 : 40)}`,
          background: mix(color, dim ? 16 : 10),
        }}
      >
        <span
          className="h-2 w-2 shrink-0 rounded-full"
          style={{ background: color, boxShadow: glow ? `0 0 6px ${color}` : undefined }}
        />
        {STATE_INFO[state].label}
      </div>
    </foreignObject>
  );
}

/* 边标签：贴在连线中段 */
function EdgeLabel({
  x,
  y,
  text,
  state,
}: {
  x: number;
  y: number;
  text: string;
  state?: State;
}) {
  const color = state ? STATE_VAR[state] : "var(--accent)";
  const w = text.length * 11 + 18;
  return (
    <foreignObject x={x - w / 2} y={y - 11} width={w} height={22} overflow="visible">
      <div
        className="flex h-full items-center justify-center rounded-md font-mono text-[10px] font-bold tracking-[0.08em]"
        style={{ color, border: `1px solid ${mix(color, 35)}`, background: mix(color, 9) }}
      >
        {text}
      </div>
    </foreignObject>
  );
}

export function StateDecisionFlow() {
  return (
    <div data-testid="state-decision-flow" className="overflow-x-auto">
      <svg
        viewBox={`0 0 ${VB_W} ${VB_H}`}
        className="mx-auto block h-auto w-full min-w-[560px] max-w-[760px]"
        role="img"
        aria-label="状态判定决策流程图"
      >
        {/* ── 连线（先画，置于节点下层） ── */}
        <g fill="none" stroke={STROKE} strokeWidth={1.5}>
          {/* authQ → 拒登 / SSH 可达?（分叉横线 y=84） */}
          <path d={elbow({ x: P.authQ.x, y: P.authQ.y + 38 }, { x: P.authfail.x, y: P.authfail.y }, 84)} />
          <path d={elbow({ x: P.authQ.x, y: P.authQ.y + 38 }, { x: P.root.x, y: P.root.y }, 84)} />
          {/* root → 失联 / 有人在用?（分叉横线 y=180） */}
          <path d={elbow({ x: P.root.x, y: P.root.y + 38 }, { x: P.unreach.x, y: P.unreach.y }, 180)} />
          <path d={elbow({ x: P.root.x, y: P.root.y + 38 }, { x: P.q2.x, y: P.q2.y }, 180)} />
          {/* q2 → qL / qR（分叉横线 y=285） */}
          <path d={elbow({ x: P.q2.x, y: P.q2.y + 38 }, { x: P.qL.x, y: P.qL.y }, 285)} />
          <path d={elbow({ x: P.q2.x, y: P.q2.y + 38 }, { x: P.qR.x, y: P.qR.y }, 285)} />
          {/* qL → 占用 / 在用（分叉横线 y=412） */}
          <path d={elbow({ x: P.qL.x, y: P.qL.y + 38 }, { x: P.busy.x, y: P.busy.y }, 412)} />
          <path d={elbow({ x: P.qL.x, y: P.qL.y + 38 }, { x: P.occ.x, y: P.occ.y }, 412)} />
          {/* qR → 空跑 / 空闲（分叉横线 y=412） */}
          <path d={elbow({ x: P.qR.x, y: P.qR.y + 38 }, { x: P.idle.x, y: P.idle.y }, 412)} />
          <path d={elbow({ x: P.qR.x, y: P.qR.y + 38 }, { x: P.free.x, y: P.free.y }, 412)} />
        </g>

        {/* ── 边标签 ── */}
        <EdgeLabel x={(P.authQ.x + P.authfail.x) / 2 - 10} y={76} text="是" state="AUTHFAIL" />
        <EdgeLabel x={P.root.x + 24} y={104} text="否" />
        <EdgeLabel x={(P.root.x + P.unreach.x) / 2 - 10} y={172} text="否 / 无信号" state="UNREACH" />
        <EdgeLabel x={P.q2.x + 24} y={196} text="是" />
        <EdgeLabel x={P.qL.x - 28} y={277} text="有人" state="BUSY" />
        <EdgeLabel x={P.qR.x + 28} y={277} text="没人" />
        <EdgeLabel x={P.busy.x - 6} y={430} text="高" state="BUSY" />
        <EdgeLabel x={P.occ.x + 6} y={430} text="不高" />
        <EdgeLabel x={P.idle.x - 6} y={430} text="高" state="IDLE_R" />
        <EdgeLabel x={P.free.x + 6} y={430} text="低" />

        {/* ── 节点 ── */}
        <QNode at={P.authQ} w={120}>登录被拒?</QNode>
        <QNode at={P.root} w={120}>SSH 可达?</QNode>
        <QNode at={P.q2} w={120}>有人在用?</QNode>
        <QNode at={P.qL} w={104}>负载高?</QNode>
        <QNode at={P.qR} w={104}>负载高?</QNode>
        <Leaf at={P.authfail} w={100} state="AUTHFAIL" />
        <Leaf at={P.unreach} w={100} state="UNREACH" />
        <Leaf at={P.busy} w={100} state="BUSY" />
        <Leaf at={P.occ} w={100} state="OCCUPIED" />
        <Leaf at={P.idle} w={100} state="IDLE_R" />
        <Leaf at={P.free} w={100} state="FREE" />
      </svg>
    </div>
  );
}
