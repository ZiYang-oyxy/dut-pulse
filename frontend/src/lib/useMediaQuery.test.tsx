import { act, renderHook } from "@testing-library/react";
import { afterEach, vi } from "vitest";
import { useMediaQuery } from "./useMediaQuery";

const originalMatchMedia = window.matchMedia;

afterEach(() => {
  Object.defineProperty(window, "matchMedia", {
    configurable: true,
    value: originalMatchMedia,
  });
});

function installMatchMedia(initial: boolean) {
  let matches = initial;
  const listeners = new Set<() => void>();
  Object.defineProperty(window, "matchMedia", {
    configurable: true,
    value: vi.fn((query: string) => ({
      get matches() { return matches; },
      media: query,
      onchange: null,
      addEventListener: (_type: string, listener: () => void) => listeners.add(listener),
      removeEventListener: (_type: string, listener: () => void) => listeners.delete(listener),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
  return (next: boolean) => {
    matches = next;
    for (const listener of listeners) listener();
  };
}

test("returns the current media query match", () => {
  installMatchMedia(true);
  const { result } = renderHook(() => useMediaQuery("(max-width: 767px)"));
  expect(result.current).toBe(true);
  expect(window.matchMedia).toHaveBeenCalledWith("(max-width: 767px)");
});

test("updates when the media query changes", () => {
  const setMatches = installMatchMedia(false);
  const { result } = renderHook(() => useMediaQuery("(max-width: 767px)"));
  act(() => setMatches(true));
  expect(result.current).toBe(true);
});

test("uses the explicit fallback when matchMedia is unavailable", () => {
  Object.defineProperty(window, "matchMedia", { configurable: true, value: undefined });
  const { result } = renderHook(() => useMediaQuery("print", true));
  expect(result.current).toBe(true);
});
