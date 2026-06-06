import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useReducer,
  useRef,
} from "react";
import type { ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Info, X } from "lucide-react";
import { Icon } from "./Icon";

export type ToastVariant = "success" | "error" | "info";

interface ToastItem {
  id: string;
  variant: ToastVariant;
  message: string;
  testId?: string;
}

type Action =
  | { type: "push"; item: ToastItem }
  | { type: "dismiss"; id: string };

function reducer(state: ToastItem[], a: Action): ToastItem[] {
  if (a.type === "push") return [...state, a.item];
  return state.filter((t) => t.id !== a.id);
}

interface Ctx {
  push: (variant: ToastVariant, message: string, opts?: { testId?: string }) => string;
  dismiss: (id: string) => void;
}

const ToastCtx = createContext<Ctx | null>(null);

const ICON: Record<ToastVariant, typeof CheckCircle2> = {
  success: CheckCircle2,
  error: AlertTriangle,
  info: Info,
};

const STRIPE: Record<ToastVariant, string> = {
  success: "bg-state-free",
  error: "bg-state-busy",
  info: "bg-accent",
};

const FG: Record<ToastVariant, string> = {
  success: "text-state-free",
  error: "text-state-busy",
  info: "text-accent",
};

let seq = 0;
function nextId(): string {
  seq += 1;
  return `t-${seq}-${Math.random().toString(36).slice(2, 8)}`;
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, dispatch] = useReducer(reducer, [] as ToastItem[]);
  const timers = useRef(new Map<string, ReturnType<typeof setTimeout>>());

  const dismiss = useCallback((id: string) => {
    const t = timers.current.get(id);
    if (t) clearTimeout(t);
    timers.current.delete(id);
    dispatch({ type: "dismiss", id });
  }, []);

  const push = useCallback<Ctx["push"]>(
    (variant, message, opts) => {
      const id = nextId();
      dispatch({ type: "push", item: { id, variant, message, testId: opts?.testId } });
      timers.current.set(
        id,
        setTimeout(() => dismiss(id), 4000),
      );
      return id;
    },
    [dismiss],
  );

  useEffect(() => {
    return () => {
      timers.current.forEach(clearTimeout);
      timers.current.clear();
    };
  }, []);

  const value = useMemo(() => ({ push, dismiss }), [push, dismiss]);

  return (
    <ToastCtx.Provider value={value}>
      {children}
      <div
        data-testid="toast-region"
        className="fixed top-4 right-4 z-50 flex flex-col gap-2 pointer-events-none"
      >
        {items.map((t) => {
          const I = ICON[t.variant];
          return (
            <div
              key={t.id}
              role="status"
              data-testid={t.testId ?? "toast"}
              data-variant={t.variant}
              className="pointer-events-auto bg-surface border border-border rounded-md shadow-toast
                         px-3 py-2 text-sm flex items-start gap-2 min-w-[260px] max-w-[420px]"
            >
              <span className={`w-1 self-stretch rounded-sm ${STRIPE[t.variant]}`} />
              <Icon as={I} size={16} className={FG[t.variant]} />
              <span className="flex-1 text-fg leading-snug">{t.message}</span>
              <button
                type="button"
                onClick={() => dismiss(t.id)}
                aria-label="关闭"
                className="text-fg-muted hover:text-fg"
              >
                <Icon as={X} size={14} />
              </button>
            </div>
          );
        })}
      </div>
    </ToastCtx.Provider>
  );
}

export function useToast() {
  const ctx = useContext(ToastCtx);
  if (!ctx) throw new Error("useToast must be used within <ToastProvider>");
  return useMemo(
    () => ({
      success: (m: string, o?: { testId?: string }) => ctx.push("success", m, o),
      error: (m: string, o?: { testId?: string }) => ctx.push("error", m, o),
      info: (m: string, o?: { testId?: string }) => ctx.push("info", m, o),
    }),
    [ctx],
  );
}
