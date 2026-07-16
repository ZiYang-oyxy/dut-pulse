import type { MouseEvent } from "react";
import { bucketBg } from "../../lib/states";
import type { HeatmapBucket, State } from "../../types";
import { stateLabel } from "../../lib/states";

const STATE_KEYS: State[] = ["BUSY", "OCCUPIED", "IDLE_R", "FREE", "UNREACH", "AUTHFAIL"];

function bucketLabel(b: string): string {
  if (b === "NONE") return "—";
  if ((STATE_KEYS as string[]).includes(b)) return stateLabel(b as State);
  return b;
}

// 桶 → 代表色字符串(对象桶取 dom,字符串桶取自身)。
function bucketDom(b: HeatmapBucket): string {
  return typeof b === "string" ? b : b.dom;
}

// 桶 → 状态分布(单状态桶返 undefined,多状态桶返 dist map)。
function bucketDist(b: HeatmapBucket): Partial<Record<State, number>> | undefined {
  return typeof b === "string" ? undefined : b.dist;
}

interface Props {
  buckets: HeatmapBucket[];
  ariaLabel?: string;
  testId?: string;
  /**
   * 被预约覆盖的桶索引集合(原始 heatmap 索引,与 data-idx 同基准)。
   * 命中的桶右上角叠一个紫色小点,标识"该时段有人预约"。
   */
  reservedIdx?: Set<number>;
  /**
   * 逐桶悬停回调(零延迟富信息浮层)。idx 为原始 heatmap 索引(已含 skipped)。
   * dist 仅在桶内多状态共存时透出,单状态/NONE 桶为 undefined。
   */
  onCellEnter?: (
    rect: DOMRect,
    idx: number,
    state: string,
    dist?: Partial<Record<State, number>>,
  ) => void;
  onCellLeave?: () => void;
}

export function Heatbar({
  buckets,
  ariaLabel = "state heatmap",
  testId,
  reservedIdx,
  onCellEnter,
  onCellLeave,
}: Props) {
  // 大量前导 NONE(从未上报)会让热力条几乎全灰、淹没尾部真实状态。
  // 当全部都是 NONE 时仍渲染整条灰色作为"无数据"提示;否则只渲染从首个非 NONE
  // 段起的尾部,保留底色作为"空白"的占位。
  const firstReal = buckets.findIndex((b) => b !== "NONE");
  const visible = firstReal < 0 ? buckets : buckets.slice(firstReal);
  const skipped = firstReal < 0 ? 0 : firstReal;
  const cellTestIdPrefix = testId ?? "heatbar";

  // 事件委托:容器级单个 onMouseOver/onMouseLeave 取代 per-cell 闭包。
  // 桶可达 N×84,逐桶挂 listener + 闭包在 N>500 台时显著拖慢首屏与重渲;
  // 委托后 listener 恒为 2 个,cell 仅是无 handler 的静态 DOM。
  // idx/state/dist 经 data-* 透传,避免闭包捕获 buckets。
  function handleOver(e: MouseEvent<HTMLDivElement>) {
    if (!onCellEnter) return;
    const cell = (e.target as HTMLElement).closest<HTMLElement>("[data-idx]");
    if (!cell) return;
    let dist: Partial<Record<State, number>> | undefined;
    const raw = cell.dataset.dist;
    if (raw) {
      try {
        dist = JSON.parse(raw) as Partial<Record<State, number>>;
      } catch {
        dist = undefined;
      }
    }
    onCellEnter(
      cell.getBoundingClientRect(),
      Number(cell.dataset.idx),
      cell.dataset.state ?? "NONE",
      dist,
    );
  }

  return (
    <div
      role="img"
      aria-label={ariaLabel}
      data-testid={testId ?? "heatbar"}
      data-len={buckets.length}
      data-skipped={skipped}
      className="flex items-stretch h-[18px] rounded-[3px] overflow-hidden bg-border/60 gap-[2px] w-full"
      onMouseOver={onCellEnter ? handleOver : undefined}
      onMouseLeave={onCellEnter ? onCellLeave : undefined}
    >
      {skipped > 0 && (
        <div
          aria-hidden="true"
          className="bg-border/30"
          style={{ flex: skipped }}
          title="无数据"
        />
      )}
      {visible.map((b, i) => {
        const dom = bucketDom(b);
        const dist = bucketDist(b);
        const idx = i + skipped;
        const reserved = reservedIdx?.has(idx) ?? false;
        return (
        <div
          key={idx}
          data-testid={`${cellTestIdPrefix}-cell-${idx}`}
          data-state={dom}
          data-idx={idx}
          data-reserved={reserved ? "true" : undefined}
          data-dist={dist ? JSON.stringify(dist) : undefined}
          className={`relative flex-1 group ${bucketBg(dom)}`}
          // 无回调时退化为原生 title 兜底,保持既有行为;
          // 有回调时由容器级委托统一处理,cell 不再各自挂 handler/title。
          title={onCellEnter ? undefined : bucketLabel(dom)}
        >
          <span
            aria-hidden="true"
            className="pointer-events-none absolute inset-y-0 left-1/2 w-px bg-accent opacity-0 group-hover:opacity-100 shadow-[0_0_6px_var(--accent)] transition-opacity"
          />
          {reserved && (
            <span
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 flex items-center justify-center"
            >
              <span
                data-testid={`${cellTestIdPrefix}-resv-${idx}`}
                className="h-[5px] w-[5px] rounded-full bg-black"
              />
            </span>
          )}
        </div>
        );
      })}
    </div>
  );
}
