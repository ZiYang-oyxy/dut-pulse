import { useQueryClient } from "@tanstack/react-query";

export const REFRESH_KEYS: ReadonlyArray<readonly unknown[]> = [
  ["hosts"],
  ["host"],
  ["summary"],
  ["settings"],
];

export function useManualRefresh() {
  const qc = useQueryClient();
  function refresh() {
    REFRESH_KEYS.forEach((k) => qc.invalidateQueries({ queryKey: k as unknown[] }));
  }
  return { refresh, keys: REFRESH_KEYS };
}
