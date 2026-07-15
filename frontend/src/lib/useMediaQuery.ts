import { useCallback, useMemo, useSyncExternalStore } from "react";

/** Subscribe to a CSS media query without duplicating breakpoint state in components. */
export function useMediaQuery(query: string, serverFallback = false): boolean {
  const mediaQuery = useMemo(
    () =>
      typeof window !== "undefined" && typeof window.matchMedia === "function"
        ? window.matchMedia(query)
        : null,
    [query],
  );

  const subscribe = useCallback(
    (onChange: () => void) => {
      if (!mediaQuery) return () => undefined;
      mediaQuery.addEventListener("change", onChange);
      return () => mediaQuery.removeEventListener("change", onChange);
    },
    [mediaQuery],
  );

  const getSnapshot = useCallback(
    () => mediaQuery?.matches ?? serverFallback,
    [mediaQuery, serverFallback],
  );
  const getServerSnapshot = useCallback(() => serverFallback, [serverFallback]);

  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
}
