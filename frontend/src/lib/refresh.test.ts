import { describe, expect, it, vi } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { createElement } from "react";
import { REFRESH_KEYS, useManualRefresh } from "./refresh";

function makeWrapper() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  function Wrapper({ children }: { children: ReactNode }) {
    return createElement(QueryClientProvider, { client: qc }, children);
  }
  return { qc, Wrapper };
}

describe("REFRESH_KEYS", () => {
  it("exports 4 keys", () => {
    expect(REFRESH_KEYS).toHaveLength(4);
    expect(REFRESH_KEYS.map((k) => k[0])).toEqual(["hosts", "host", "summary", "settings"]);
  });
});

describe("useManualRefresh", () => {
  it("refresh() calls invalidateQueries once per key", () => {
    const { qc, Wrapper } = makeWrapper();
    const spy = vi.spyOn(qc, "invalidateQueries");

    const { result } = renderHook(() => useManualRefresh(), { wrapper: Wrapper });
    result.current.refresh();

    expect(spy).toHaveBeenCalledTimes(4);
    REFRESH_KEYS.forEach((k, i) => {
      expect(spy).toHaveBeenNthCalledWith(i + 1, { queryKey: k });
    });
  });

  it("returns same REFRESH_KEYS reference (not a copy)", () => {
    const { Wrapper } = makeWrapper();
    const { result } = renderHook(() => useManualRefresh(), { wrapper: Wrapper });
    expect(result.current.keys).toBe(REFRESH_KEYS);
  });
});
