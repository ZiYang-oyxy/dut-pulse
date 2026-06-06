import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Loader2 } from "lucide-react";
import { ApiError, getSettings, patchSettings } from "../lib/api";
import type { Settings } from "../types";
import { ErrorBanner } from "./ui/ErrorBanner";
import { Skeleton } from "./ui/Skeleton";
import { Icon } from "./ui/Icon";
import { useToast } from "./ui/Toast";

interface NumField {
  key: keyof Settings;
  label: string;
  hint: string;
  step: number;
  min?: number;
  max?: number;
  unit?: string;
}

const NUM_FIELDS: NumField[] = [
  { key: "load_busy_thr", label: "占用 负载阈值", hint: "load_5m / nproc ≥ 此值 → 占用", step: 0.05, min: 0, max: 4, unit: "ratio" },
  { key: "active_idle_min", label: "活跃用户判定空闲阈值(分钟)", hint: "会话空闲 < N 分钟 → 视为活跃用户", step: 1, min: 1, unit: "min" },
  { key: "stale_days", label: "沉寂 判定天数", hint: "无登录 > N 天 → 标记 沉寂", step: 1, min: 1, unit: "day" },
  { key: "sample_interval_sec", label: "采样间隔(秒)", hint: "每多少秒采一次", step: 5, min: 10, unit: "sec" },
  { key: "ssh_timeout_sec", label: "SSH 超时(秒)", hint: "单机 SSH 上限", step: 1, min: 1, unit: "sec" },
  { key: "ssh_concurrency", label: "SSH 并发", hint: "并发采集数", step: 1, min: 1, max: 64, unit: "n" },
  { key: "retention_days", label: "保留天数", hint: "samples 保留天数", step: 1, min: 7, unit: "day" },
  { key: "raw_excerpt_keep_hours", label: "原文保留(小时)", hint: "原文片段保留小时数", step: 1, min: 1, unit: "hr" },
];

interface Section {
  title: string;
  desc?: string;
  keys: Array<keyof Settings>;
}

const SECTIONS: Section[] = [
  {
    title: "判定阈值",
    desc: "决定主机被归类为 占用/活跃/沉寂 的边界",
    keys: ["load_busy_thr", "active_idle_min", "stale_days"],
  },
  {
    title: "采样",
    desc: "采集频率与并发上限",
    keys: ["sample_interval_sec", "ssh_timeout_sec", "ssh_concurrency"],
  },
  {
    title: "留存",
    desc: "历史数据保留时长",
    keys: ["retention_days", "raw_excerpt_keep_hours"],
  },
];

function FormSkeleton() {
  return (
    <div data-testid="settings-skeleton" className="grid grid-cols-1 md:grid-cols-2 gap-3 max-w-3xl">
      {Array.from({ length: 8 }).map((_, i) => (
        <div key={i} className="bg-surface border border-border rounded-lg p-3 space-y-2">
          <Skeleton className="h-3 w-32" />
          <Skeleton className="h-7 w-full" />
          <Skeleton className="h-3 w-40" />
        </div>
      ))}
      <div className="bg-surface border border-border rounded-lg p-3 md:col-span-2 space-y-2">
        <Skeleton className="h-3 w-32" />
        <Skeleton className="h-7 w-full" />
      </div>
    </div>
  );
}

export function SettingsForm() {
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ["settings"], queryFn: getSettings });
  const m = useMutation({
    mutationFn: (patch: Partial<Settings>) => patchSettings(patch),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: ["settings"] });
      qc.invalidateQueries({ queryKey: ["summary"] });
      qc.invalidateQueries({ queryKey: ["hosts"] });
      const key = Object.keys(vars)[0] ?? "";
      const label = NUM_FIELDS.find((f) => f.key === key)?.label ?? key;
      toast.success(`已保存 · ${label}`, { testId: "settings-saved" });
    },
    onError: (err) => {
      const msg =
        err instanceof ApiError
          ? `${(err.body as { error?: string })?.error ?? err.status}`
          : (err as Error).message;
      toast.error(`保存失败 · ${msg}`);
    },
  });

  const [draft, setDraft] = useState<Partial<Settings>>({});

  if (q.isLoading) return <FormSkeleton />;
  if (q.isError) {
    const msg =
      q.error instanceof ApiError
        ? `settings api ${q.error.status}`
        : (q.error as Error).message;
    return <ErrorBanner message={msg} />;
  }
  if (!q.data) return null;

  const cur = { ...q.data, ...draft };

  function commit<K extends keyof Settings>(key: K, value: Settings[K]) {
    if (q.data && q.data[key] === value) return;
    m.mutate({ [key]: value } as Partial<Settings>);
  }

  function renderField(f: NumField) {
    return (
      <label
        key={f.key as string}
        className="bg-surface border border-border rounded-lg p-3 block hover:border-border-strong transition-colors"
      >
        <div className="font-mono text-[10px] uppercase tracking-[0.18em] text-fg-subtle">{f.label}</div>
        <div className="relative mt-1">
          <input
            type="number"
            data-testid={`setting-${f.key as string}`}
            step={f.step}
            min={f.min}
            max={f.max}
            value={(cur[f.key] as number | undefined) ?? 0}
            onChange={(e) => setDraft((d) => ({ ...d, [f.key]: Number(e.target.value) }))}
            onBlur={(e) => commit(f.key, Number(e.target.value) as Settings[typeof f.key])}
            disabled={m.isPending}
            className="bg-bg border border-border rounded-md px-3 py-2 w-full text-sm font-mono text-fg
                       focus:border-accent focus:shadow-[0_0_0_2px_var(--accent-glow)] outline-none
                       hover:border-border-strong
                       disabled:opacity-60 transition-colors"
          />
          {f.unit && !m.isPending && (
            <span
              data-testid={`unit-${f.key as string}`}
              aria-hidden="true"
              className="absolute right-2 top-1/2 -translate-y-1/2 font-mono text-[9px] uppercase tracking-wider text-accent/80 pointer-events-none"
            >
              {f.unit}
            </span>
          )}
          {m.isPending && (
            <Icon
              as={Loader2}
              size={12}
              className="absolute right-2 top-1/2 -translate-y-1/2 text-fg-muted animate-[spin_1s_linear_infinite]"
            />
          )}
        </div>
        <div className="text-xs text-fg-muted mt-1">{f.hint}</div>
      </label>
    );
  }

  return (
    <div data-testid="settings-form" className="space-y-6 max-w-3xl">
      {SECTIONS.map((sec) => {
        const fields = NUM_FIELDS.filter((f) => sec.keys.includes(f.key));
        return (
          <section key={sec.title} className="space-y-3">
            <header className="space-y-0.5">
              <h3 className="relative pl-3 text-sm font-semibold text-fg
                             before:absolute before:left-0 before:top-1/2 before:-translate-y-1/2
                             before:w-[3px] before:h-4 before:bg-accent before:rounded-full">
                {sec.title}
              </h3>
              {sec.desc && <p className="text-xs text-fg-muted pl-3">{sec.desc}</p>}
            </header>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {fields.map(renderField)}
            </div>
          </section>
        );
      })}
      <section className="space-y-3">
        <header className="space-y-0.5 flex items-center gap-2">
          <h3 className="relative pl-3 text-sm font-semibold text-fg
                         before:absolute before:left-0 before:top-1/2 before:-translate-y-1/2
                         before:w-[3px] before:h-4 before:bg-accent before:rounded-full">
            通知
          </h3>
          <span className="px-1.5 py-0.5 rounded text-[10px] uppercase tracking-wider
                           border border-amber-400/40 text-amber-300 bg-amber-400/10">
            Beta
          </span>
        </header>
        <label className="bg-surface border border-border rounded-lg p-3 block opacity-70">
          <div className="text-xs uppercase tracking-wider text-fg-muted">Webhook URL (V2)</div>
          <input
            type="text"
            data-testid="setting-webhook_url"
            value={(cur.webhook_url as string | null | undefined) ?? ""}
            onChange={(e) => setDraft((d) => ({ ...d, webhook_url: e.target.value || null }))}
            onBlur={(e) =>
              commit(
                "webhook_url",
                (e.target.value || null) as Settings["webhook_url"],
              )
            }
            disabled
            placeholder="V2 才会启用"
            className="bg-bg border border-border rounded-md px-2 py-1.5 mt-1 w-full text-fg-muted font-mono
                       cursor-not-allowed"
          />
          <div className="text-xs text-fg-muted mt-1">V2 通知接口 · 当前未启用</div>
        </label>
      </section>
    </div>
  );
}
