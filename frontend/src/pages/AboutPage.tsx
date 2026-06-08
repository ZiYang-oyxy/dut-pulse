import { Link } from "react-router-dom";
import type { State } from "../types";
import { STATE_INFO, STALE_INFO, stateDot } from "../lib/states";
import { StateDecisionFlow } from "../components/StateDecisionFlow";

const STATES: State[] = ["BUSY", "OCCUPIED", "IDLE_R", "FREE", "UNREACH", "AUTHFAIL"];
const COLOR_NAME: Record<State, string> = {
  BUSY: "红",
  OCCUPIED: "橙",
  IDLE_R: "蓝",
  FREE: "绿",
  UNREACH: "灰",
  AUTHFAIL: "紫",
};

const EVIDENCE = [
  { k: "①", t: "SSH 活跃", p: "有 pts 用户,且最近空闲 ≤ active_idle_min" },
  { k: "②", t: "pts 前台命令", p: "前台终端正在跑非 shell 命令" },
  { k: "③", t: "detached 用户进程", p: "脱离终端但 CPU / 内存超阈值的用户进程" },
  { k: "④", t: "tmux / screen", p: "会话内仍有用户进程在跑" },
];

function SecHead({ num, children }: { num: string; children: string }) {
  return (
    <div className="flex items-center gap-2.5 mb-3">
      <span className="font-mono text-[11px] font-bold text-accent border border-border-strong rounded-md px-1.5 py-px">
        {num}
      </span>
      <h2 className="text-[15px] font-semibold">{children}</h2>
    </div>
  );
}

export default function AboutPage() {
  return (
    <div data-testid="page-about" className="max-w-3xl mx-auto space-y-6">
      {/* 标题 */}
      <div>
        <div className="font-mono text-[10px] uppercase tracking-[0.18em] text-accent mb-2">
          DUT PULSE · 帮助
        </div>
        <h1 className="text-2xl font-semibold">状态说明与判定逻辑</h1>
        <p className="text-fg-muted mt-2 max-w-2xl">
          本工具只判断<span className="text-fg font-semibold">机器在不在被使用</span>,不识别“谁”在用。
          每台 DUT 按“<span className="text-fg font-semibold">登录 / 可达 / 是否在用 × 负载高低</span>”归入下面 6 个状态之一,另叠加「沉寂」标记。
        </p>
      </div>

      {/* 01 图例 */}
      <section id="legend" data-testid="about-legend">
        <SecHead num="01">状态图例</SecHead>
        <div className="bg-surface border border-border rounded-xl p-1 shadow-panel">
          {STATES.map((s) => (
            <div
              key={s}
              data-testid={`about-legend-row-${s}`}
              className="grid grid-cols-[16px_64px_1fr_56px] gap-3 items-center px-3.5 py-2.5 rounded-lg hover:bg-[var(--row-hover)]"
            >
              <span className={`w-2.5 h-2.5 rounded-full ${stateDot(s)}`} aria-hidden="true" />
              <span className="font-semibold">{STATE_INFO[s].label}</span>
              <span className="text-fg-muted text-[13px]">{STATE_INFO[s].desc}</span>
              <span className="font-mono text-[10px] text-fg-subtle text-right">{COLOR_NAME[s]}</span>
            </div>
          ))}
          <div className="flex items-center gap-2.5 px-3.5 pt-2.5 pb-1 text-fg-subtle font-mono text-[10px] uppercase tracking-[0.16em]">
            <span className="flex-1 border-t border-dashed border-state-stale opacity-50" />
            以下为叠加标记 · 非独立状态
            <span className="flex-1 border-t border-dashed border-state-stale opacity-50" />
          </div>
          <div
            data-testid="about-legend-row-STALE"
            className="grid grid-cols-[16px_64px_1fr_56px] gap-3 items-center px-3.5 py-2.5"
          >
            <span className="w-2.5 h-2.5 rounded-full border border-dashed border-state-stale" aria-hidden="true" />
            <span className="font-semibold text-fg-muted">{STALE_INFO.label}</span>
            <span className="text-fg-muted text-[13px]">{STALE_INFO.desc}</span>
            <span className="font-mono text-[10px] text-fg-subtle text-right">虚线</span>
          </div>
        </div>
      </section>

      {/* 02 判定流程 */}
      <section id="logic" data-testid="about-logic">
        <SecHead num="02">判定流程</SecHead>
        <div className="bg-surface border border-border rounded-xl p-4 shadow-panel">
          <StateDecisionFlow />
        </div>
      </section>

      {/* 03 load 公式 */}
      <section id="load">
        <SecHead num="03">“负载高”怎么算 — 双段阈值</SecHead>
        <div data-testid="about-load-formula" className="bg-surface-2 border border-border rounded-xl p-4">
          <code className="font-mono text-[14px] text-accent block mb-2.5">
            load_5m ≥ max(load_busy_min, load_busy_thr × nproc)
          </code>
          <p className="text-fg-muted text-[13px]">
            小核机看绝对下限 <span className="text-fg font-semibold">load_busy_min</span>(默 4);
            大核机看比例 <span className="text-fg font-semibold">load_busy_thr × nproc</span>(默 0.1 × nproc),取较大者。
            例:8 核机 <span className="text-fg font-semibold">load_5m ≥ 4</span> 即判负载高;
            192 核机需 <span className="text-fg font-semibold">load_5m ≥ 19.2</span>。
          </p>
        </div>
      </section>

      {/* 04 在用依据 */}
      <section id="inuse">
        <SecHead num="04">“有人在用”靠什么判定 — 进程谱系</SecHead>
        <div className="bg-surface border border-border rounded-xl p-4 grid grid-cols-1 sm:grid-cols-2 gap-2.5 shadow-panel">
          {EVIDENCE.map((e) => (
            <div key={e.k} className="bg-surface-2 border border-border rounded-lg px-3.5 py-3">
              <div className="font-semibold mb-1 flex items-center gap-2">
                <span className="font-mono text-[10px] text-accent border border-border-strong rounded px-1.5">{e.k}</span>
                {e.t}
              </div>
              <p className="text-fg-muted text-[12px]">{e.p}</p>
            </div>
          ))}
          <p className="sm:col-span-2 text-fg-subtle text-[12px] text-center pt-1">
            祖先链含 sshd(子树有 pts)/ tmux / screen / dtach,或控制终端是 pts → 判为用户态。
            <span className="text-fg font-semibold">任一条成立即“在用”。</span>
          </p>
        </div>
      </section>

      {/* 05 阈值提示 */}
      <div className="flex items-center gap-3 px-4 py-3.5 rounded-xl bg-[rgba(88,214,255,.06)] border border-[rgba(88,214,255,.18)] text-fg-muted">
        <span>
          阈值 <code className="font-mono text-state-idle">load_busy_thr</code> ·{" "}
          <code className="font-mono text-state-idle">load_busy_min</code> ·{" "}
          <code className="font-mono text-state-idle">active_idle_min</code> ·{" "}
          <code className="font-mono text-state-idle">stale_days</code> 可在设置页调整,热加载即时生效。
        </span>
        <Link
          to="/settings"
          data-testid="about-settings-link"
          className="ml-auto text-accent font-semibold whitespace-nowrap hover:underline"
        >
          前往设置 →
        </Link>
      </div>
    </div>
  );
}
