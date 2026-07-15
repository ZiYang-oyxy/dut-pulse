export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || !isFinite(seconds)) return "—";
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  if (h < 24) {
    const rm = m % 60;
    return rm ? `${h}h ${rm}m` : `${h}h`;
  }
  const d = Math.floor(h / 24);
  const rh = h % 24;
  return rh ? `${d}d ${rh}h` : `${d}d`;
}

export function formatRelative(epochSec: number | null | undefined, nowSec?: number): string {
  if (epochSec == null) return "—";
  const now = nowSec ?? Math.floor(Date.now() / 1000);
  const diff = now - epochSec;
  if (diff < 5) return "just now";
  if (diff < 60) return `${diff}s ago`;
  return `${formatDuration(diff)} ago`;
}

// 比例语义:入参是 0..1 的比例(如 vacancy_rate),输出 ×100 的百分比。
// 注意:勿用于已经是 0..100 的百分数(如 cpu/mem/disk)——用 formatPercent,
// 否则 ≤1 的百分数(如 disk 1%)会被误判为比例放大 100 倍。
export function formatPct(n: number | null | undefined): string {
  if (n == null || !isFinite(n)) return "—";
  const v = n <= 1 ? n * 100 : n;
  return `${Math.round(v)}%`;
}

// 百分数语义:入参已经是 0..100 的百分数(如 cpu_busy_pct/mem_used_pct/
// disk_root_pct),直接取整,绝不再 ×100。
export function formatPercent(n: number | null | undefined): string {
  if (n == null || !isFinite(n)) return "—";
  return `${Math.round(n)}%`;
}

export function formatLoad(n: number | null | undefined): string {
  if (n == null || !isFinite(n)) return "—";
  return n.toFixed(2);
}

export function formatTs(epochSec: number | null | undefined): string {
  if (epochSec == null) return "—";
  const d = new Date(epochSec * 1000);
  const pad = (n: number) => n.toString().padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ` +
         `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export function formatTsShort(epochSec: number): string {
  const d = new Date(epochSec * 1000);
  const pad = (n: number) => n.toString().padStart(2, "0");
  return `${pad(d.getMonth() + 1)}/${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
