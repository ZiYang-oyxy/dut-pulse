import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { Icon } from "./Icon";

interface Props {
  queryKeyPrefixes?: ReadonlyArray<readonly unknown[]>;
}

const DEFAULT_PREFIXES = [
  ["hosts"],
  ["host"],
  ["summary"],
  ["settings"],
] as const;

interface Snapshot {
  fetching: boolean;
  hasError: boolean;
  latestUpdatedAt: number;
}

function startsWith(key: readonly unknown[], prefix: readonly unknown[]): boolean {
  if (prefix.length > key.length) return false;
  for (let i = 0; i < prefix.length; i++) if (key[i] !== prefix[i]) return false;
  return true;
}

function fmtAgo(ms: number): string {
  if (ms < 0) ms = 0;
  if (ms < 5_000) return "刚刚刷新";
  const s = Math.floor(ms / 1000);
  if (s < 60) return `${s}s 前`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m 前`;
  const h = Math.floor(m / 60);
  return `${h}h 前`;
}

export function RefreshIndicator({ queryKeyPrefixes = DEFAULT_PREFIXES }: Props) {
  const qc = useQueryClient();
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const id = setInterval(() => setTick((n) => n + 1), 1000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    const cache = qc.getQueryCache();
    const unsub = cache.subscribe(() => setTick((n) => n + 1));
    return unsub;
  }, [qc]);

  const snap: Snapshot = (() => {
    const cache = qc.getQueryCache();
    let fetching = false;
    let hasError = false;
    let latestUpdatedAt = 0;
    for (const q of cache.getAll()) {
      const matched = queryKeyPrefixes.some((p) => startsWith(q.queryKey as readonly unknown[], p));
      if (!matched) continue;
      if (q.state.fetchStatus === "fetching") fetching = true;
      if (q.state.status === "error") hasError = true;
      if (q.state.dataUpdatedAt > latestUpdatedAt) latestUpdatedAt = q.state.dataUpdatedAt;
    }
    return { fetching, hasError, latestUpdatedAt };
  })();

  void tick;

  if (snap.fetching) {
    return (
      <span
        data-testid="refresh-indicator"
        data-state="fetching"
        className="inline-flex items-center gap-1.5 text-xs text-accent"
      >
        <Icon as={RefreshCw} size={12} className="animate-[spin_1s_linear_infinite]" />
        刷新中…
      </span>
    );
  }
  if (snap.hasError) {
    return (
      <span
        data-testid="refresh-indicator"
        data-state="error"
        className="inline-flex items-center gap-1.5 text-xs text-state-busy"
      >
        <span className="w-1.5 h-1.5 rounded-full bg-state-busy" />
        刷新失败
      </span>
    );
  }
  const text = snap.latestUpdatedAt === 0 ? "尚未刷新" : fmtAgo(Date.now() - snap.latestUpdatedAt);
  return (
    <span
      data-testid="refresh-indicator"
      data-state="idle"
      className="text-xs text-fg-muted"
    >
      {text}
    </span>
  );
}
