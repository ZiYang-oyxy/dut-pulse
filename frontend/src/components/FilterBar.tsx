import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useSearchParams } from "react-router-dom";
import { Check, ChevronDown, Plus, RefreshCw, Search, X } from "lucide-react";
import type { ComponentType } from "react";
import type { LucideProps } from "lucide-react";
import type { State, Window } from "../types";
import {
  hasAnyFilter,
  paramsFromSearch,
  searchFromParams,
} from "../lib/filters";
import { stateLabel } from "../lib/states";
import { MultiSelect, type MultiSelectOption } from "./ui/MultiSelect";
import { Button } from "./ui/Button";
import { RefreshIndicator } from "./ui/RefreshIndicator";
import { useManualRefresh, REFRESH_KEYS } from "../lib/refresh";
import {
  addTag,
  getFiltersSnapshot,
  getTagCatalogSnapshot,
  removeTag,
  saveFilters,
  subscribe,
  TAG_MAX_LEN,
} from "../lib/localStore";
import type { StoredFilters } from "../lib/localStore";

const WINDOWS: Window[] = ["24h", "7d", "30d"];
const STATES: State[] = ["BUSY", "OCCUPIED", "IDLE_R", "FREE", "UNREACH", "AUTHFAIL"];
const STATE_OPTIONS: MultiSelectOption[] = STATES.map((s) => ({
  value: s,
  label: stateLabel(s),
}));

interface Props {
  categoryOptions: MultiSelectOption[];
  groupOptions: MultiSelectOption[];
  tagOptions: MultiSelectOption[];
  /** 隐藏 state 多选(Insights 不需要) */
  hideState?: boolean;
  /** 隐藏右侧"刷新"按钮 + RefreshIndicator(Insights 当前不需要) */
  hideRefresh?: boolean;
  /** 隐藏时间窗切换条(Insights 整合页里每个图自带固定窗口) */
  hideWindow?: boolean;
  /** URL 缺省 window 时使用此值(默认 24h) */
  defaultWindow?: Window;
}

interface IconInputProps {
  testId: string;
  placeholder: string;
  className?: string;
  icon: ComponentType<LucideProps>;
  initial: string;
  onCommit: (next: string | undefined) => void;
}

function IconInput({
  testId,
  placeholder,
  className = "",
  icon: IconCmp,
  initial,
  onCommit,
}: IconInputProps) {
  const [val, setVal] = useState(initial);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => setVal(initial), [initial]);

  function commit(next: string) {
    onCommit(next || undefined);
  }

  function schedule(next: string) {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => commit(next), 200);
  }

  return (
    <div className={`relative ${className}`}>
      <IconCmp
        size={14}
        strokeWidth={1.75}
        className="absolute left-2.5 top-1/2 -translate-y-1/2 text-fg-subtle pointer-events-none"
        aria-hidden="true"
      />
      <input
        data-testid={testId}
        placeholder={placeholder}
        value={val}
        onChange={(e) => {
          setVal(e.target.value);
          schedule(e.target.value);
        }}
        onBlur={(e) => {
          if (timer.current) clearTimeout(timer.current);
          commit(e.target.value);
        }}
        className="w-full bg-bg border border-border rounded-md pl-8 pr-2 py-1.5 text-sm font-mono
                   text-fg placeholder:text-fg-subtle
                   hover:border-border-strong
                   focus:border-accent focus:shadow-[0_0_0_2px_var(--accent-glow)] focus:outline-none
                   transition-colors"
      />
    </div>
  );
}

type ChipKey = "q" | "category" | "group" | "tag" | "state";

interface ActiveChipsProps {
  cur: ReturnType<typeof paramsFromSearch>;
  localTags: string[];
  onClear: (key: ChipKey) => void;
  onClearAll: () => void;
}

function ActiveFilterChips({ cur, localTags, onClear, onClearAll }: ActiveChipsProps) {
  const items: { key: ChipKey; label: string; value: string }[] = [];
  if (cur.q) items.push({ key: "q", label: "搜索", value: cur.q });
  if (cur.category && cur.category.length > 0)
    items.push({ key: "category", label: "类型", value: cur.category.join(",") });
  if (cur.group && cur.group.length > 0)
    items.push({ key: "group", label: "分组", value: cur.group.join(",") });
  if (localTags.length > 0)
    items.push({ key: "tag", label: "标签", value: localTags.join(",") });
  if (cur.state && cur.state.length > 0)
    items.push({ key: "state", label: "状态", value: cur.state.map(stateLabel).join(",") });
  if (items.length === 0) return null;
  return (
    <div
      data-testid="active-filters"
      className="flex flex-wrap items-center gap-1.5 mt-2 pt-2 border-t border-border"
    >
      <span className="font-mono text-[10px] uppercase tracking-[0.18em] text-fg-subtle mr-1">
        active
      </span>
      {items.map((it) => (
        <button
          key={it.key}
          type="button"
          data-testid={`active-${it.key}`}
          onClick={() => onClear(it.key)}
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-sm
                     font-mono text-[10px] font-bold uppercase tracking-[0.14em]
                     bg-[rgba(0,224,164,.10)] border border-[rgba(0,224,164,.35)] text-accent
                     hover:bg-[rgba(0,224,164,.18)]"
        >
          <span>
            {it.label}={it.value}
          </span>
          <X size={10} strokeWidth={2.4} />
        </button>
      ))}
      <button
        type="button"
        data-testid="filter-clear"
        onClick={onClearAll}
        className="ml-auto font-mono text-[10px] uppercase tracking-[0.18em] text-fg-subtle hover:text-fg"
      >
        清空全部 ✕
      </button>
    </div>
  );
}

interface LocalTagPickerProps {
  value: string[];
  onChange: (next: string[]) => void;
}

function LocalTagPicker({ value, onChange }: LocalTagPickerProps) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  // 内联二次确认：保存"待确认删除"的 tag 名 + 自动复位定时器,与原生 window.confirm 区分。
  const [pendingDelete, setPendingDelete] = useState<string | null>(null);
  const pendingTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const options = useSyncExternalStore(
    subscribe,
    getTagCatalogSnapshot,
    getTagCatalogSnapshot,
  );

  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
        setDraft("");
        clearPendingDelete();
      }
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [open]);

  // 关闭面板时清掉定时器,防止 unmount 后回调触发 setState
  useEffect(() => {
    return () => {
      if (pendingTimerRef.current) clearTimeout(pendingTimerRef.current);
    };
  }, []);

  function clearPendingDelete() {
    if (pendingTimerRef.current) {
      clearTimeout(pendingTimerRef.current);
      pendingTimerRef.current = null;
    }
    setPendingDelete(null);
  }

  function toggle(tag: string) {
    onChange(value.includes(tag) ? value.filter((item) => item !== tag) : [...value, tag]);
  }

  function commitDraft() {
    const next = draft.trim().slice(0, TAG_MAX_LEN);
    if (!next) return;
    addTag(next);
    setDraft("");
    inputRef.current?.focus();
  }

  function requestDelete(tag: string) {
    // 第一次点 ✕：进入确认态,2.5s 自动复位;再点一次同一个 tag 才真的删
    if (pendingDelete === tag) {
      clearPendingDelete();
      removeTag(tag);
      return;
    }
    if (pendingTimerRef.current) clearTimeout(pendingTimerRef.current);
    setPendingDelete(tag);
    pendingTimerRef.current = setTimeout(() => setPendingDelete(null), 2500);
  }

  const isAll = value.length === 0;
  const display = isAll ? "全部标签" : value.length === 1 ? value[0] : `已选 ${value.length}`;
  const canCommit = draft.trim().length > 0;

  return (
    <div ref={containerRef} data-testid="multi-select-tags" className="relative flex-1 min-w-[160px]">
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label="tags"
        onClick={() => setOpen(!open)}
        className={`flex items-center justify-between gap-1.5 w-full min-w-0
                    bg-bg border border-border rounded-md px-2.5 h-[34px] text-sm
                    text-fg transition-colors outline-none
                    hover:border-border-strong
                    focus:border-accent focus:shadow-[0_0_0_2px_var(--accent-glow)]
                    ${!isAll ? "border-border-strong" : ""}`}
      >
        <span className={`truncate font-mono ${isAll ? "text-fg-subtle" : "text-fg"}`}>
          {display}
        </span>
        <ChevronDown
          size={14}
          className={`text-fg-subtle transition-transform ${open ? "rotate-180" : ""}`}
        />
      </button>

      {open && (
        <div
          role="listbox"
          aria-multiselectable="true"
          className="absolute z-50 mt-1 min-w-full w-max bg-surface
                     border border-border rounded-md shadow-panel
                     max-h-[280px] flex flex-col"
        >
          <div className="overflow-y-auto py-1 flex-1">
            <button
              type="button"
              role="option"
              aria-selected={isAll}
              onClick={() => onChange([])}
              className={`w-full flex items-center gap-2 px-3 py-1.5 text-sm text-left transition-colors
                          ${isAll ? "bg-[rgba(0,224,164,.10)] text-accent" : "text-fg-muted hover:bg-surface-2"}`}
            >
              <span
                className={`w-3.5 h-3.5 rounded border flex items-center justify-center shrink-0
                            ${isAll ? "bg-accent border-accent" : "border-border-strong"}`}
              >
                {isAll && <Check size={10} className="text-bg" />}
              </span>
              <span className="truncate">全部标签</span>
            </button>
            <div className="h-px bg-border mx-2 my-1" />
            {options.length > 0 ? (
              options.map((tag) => {
                const selected = value.includes(tag);
                const pending = pendingDelete === tag;
                return (
                  <div
                    key={tag}
                    className={`w-full flex items-center text-sm transition-colors
                                ${selected ? "bg-[rgba(0,224,164,.10)] text-accent" : "text-fg-muted hover:bg-surface-2"}`}
                  >
                    <button
                      type="button"
                      role="option"
                      aria-selected={selected}
                      onClick={() => toggle(tag)}
                      className="flex-1 flex items-center gap-2 px-3 py-1.5 text-left min-w-0"
                    >
                      <span
                        className={`w-3.5 h-3.5 rounded border flex items-center justify-center shrink-0
                                    ${selected ? "bg-accent border-accent" : "border-border-strong"}`}
                      >
                        {selected && <Check size={10} className="text-bg" />}
                      </span>
                      <span className="truncate">{tag}</span>
                    </button>
                    <button
                      type="button"
                      data-testid={`tag-remove-${tag}`}
                      aria-label={pending ? `确认删除标签 ${tag}` : `删除标签 ${tag}`}
                      title={pending ? "再点一次确认删除" : "删除"}
                      onClick={(e) => {
                        e.stopPropagation();
                        requestDelete(tag);
                      }}
                      className={[
                        "px-2 py-1.5 transition-colors font-mono text-[11px]",
                        pending
                          ? "text-[var(--state-busy)] bg-[rgba(255,85,119,.12)] font-bold"
                          : "text-fg-subtle hover:text-fg",
                      ].join(" ")}
                    >
                      {pending ? "确认?" : "✕"}
                    </button>
                  </div>
                );
              })
            ) : (
              <div className="px-3 py-3 text-xs text-fg-subtle text-center">暂无标签</div>
            )}
          </div>
          <div className="p-2 border-t border-border shrink-0 flex items-center gap-1.5">
            <input
              ref={inputRef}
              value={draft}
              maxLength={TAG_MAX_LEN}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  commitDraft();
                }
              }}
              aria-label="新建标签"
              placeholder="+ 新建标签"
              className="flex-1 min-w-0 px-2 py-1 text-xs font-mono
                         bg-bg text-fg rounded border border-border outline-none
                         focus:border-accent placeholder:text-fg-subtle"
            />
            <button
              type="button"
              aria-label="确认新建"
              disabled={!canCommit}
              onClick={commitDraft}
              className="inline-flex h-6 w-6 items-center justify-center rounded border border-border bg-bg
                         text-fg-subtle transition-colors
                         hover:enabled:border-accent hover:enabled:text-accent
                         disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <Plus size={12} strokeWidth={2.2} />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function filtersWithLocalTags(
  cur: ReturnType<typeof paramsFromSearch>,
  localTags: string[],
): StoredFilters {
  return {
    window: cur.window ?? "24h",
    state: cur.state ?? [],
    category: cur.category ?? [],
    group: cur.group ?? [],
    q: cur.q,
    sort: cur.sort,
    sortDir: cur.sortDir,
    localTags,
  };
}

export function FilterBar({
  categoryOptions,
  groupOptions,
  tagOptions: _tagOptions,
  hideState = false,
  hideRefresh = false,
  hideWindow = false,
  defaultWindow = "24h",
}: Props) {
  const [sp, setSp] = useSearchParams();
  const cur = paramsFromSearch(sp, { defaultWindow });
  const { refresh } = useManualRefresh();
  const storedFilters = useSyncExternalStore(subscribe, getFiltersSnapshot, getFiltersSnapshot);
  const localTags = storedFilters?.localTags ?? [];

  function patch(next: Partial<typeof cur>) {
    setSp(searchFromParams({ ...cur, ...next, tag: [] }, { defaultWindow }), { replace: true });
  }

  function clearKey(k: ChipKey) {
    if (k === "tag") {
      saveFilters(filtersWithLocalTags(cur, []));
      patch({ tag: [] } as Partial<typeof cur>);
    }
    else if (k === "category") patch({ category: [] } as Partial<typeof cur>);
    else if (k === "group") patch({ group: [] } as Partial<typeof cur>);
    else if (k === "state") patch({ state: [] } as Partial<typeof cur>);
    else patch({ [k]: undefined } as Partial<typeof cur>);
  }

  function clearAll() {
    saveFilters(filtersWithLocalTags(cur, []));
    setSp(new URLSearchParams(), { replace: true });
  }

  function setLocalTags(next: string[]) {
    saveFilters(filtersWithLocalTags(cur, next));
  }

  const win = cur.window ?? defaultWindow;

  return (
    <div
      data-testid="filter-bar"
      className="p-3 bg-surface border border-border rounded-lg shadow-panel"
    >
      <div className="flex flex-wrap items-center gap-2">
        <IconInput
          testId="filter-q"
          placeholder="搜索 hostname / ssh_target"
          className="flex-[2] min-w-[240px]"
          icon={Search}
          initial={cur.q ?? ""}
          onCommit={(v) => patch({ q: v })}
        />
        <MultiSelect
          testId="filter-category"
          ariaLabel="类型筛选"
          value={cur.category ?? []}
          options={categoryOptions}
          onChange={(v) => patch({ category: v })}
          placeholder="全部类型"
          className="flex-1 min-w-[140px]"
        />
        <MultiSelect
          testId="filter-group"
          ariaLabel="分组筛选"
          value={cur.group ?? []}
          options={groupOptions}
          onChange={(v) => patch({ group: v })}
          placeholder="全部分组"
          className="flex-1 min-w-[140px]"
        />
        <LocalTagPicker value={localTags} onChange={setLocalTags} />
        {!hideState && (
          <MultiSelect
            testId="filter-state"
            ariaLabel="状态筛选"
            value={cur.state ?? []}
            options={STATE_OPTIONS}
            onChange={(v) => patch({ state: v as State[] })}
            placeholder="全部状态"
            searchable={false}
            className="flex-1 min-w-[140px]"
          />
        )}

        {!hideWindow && (
        <div
          data-testid="window-bar"
          role="group"
          aria-label="时间窗"
          className="ml-auto inline-flex items-center bg-bg border border-border rounded-md overflow-hidden"
        >
          {WINDOWS.map((w) => {
            const active = win === w;
            return (
              <button
                key={w}
                type="button"
                data-testid={`window-${w}`}
                aria-pressed={active}
                onClick={() => patch({ window: w })}
                className={[
                  "px-3 py-1.5 font-mono text-[11px] uppercase tracking-[0.14em] transition-colors",
                  active
                    ? "text-accent shadow-[inset_0_-2px_0_var(--accent)]"
                    : "text-fg-muted hover:text-fg",
                ].join(" ")}
              >
                {w}
              </button>
            );
          })}
        </div>
        )}

        {!hideRefresh && (
        <div className="ml-3 pl-3 border-l border-border flex items-center gap-2">
          <RefreshIndicator queryKeyPrefixes={REFRESH_KEYS} />
          <Button
            variant="secondary"
            size="icon"
            icon={RefreshCw}
            aria-label="手动刷新"
            data-testid="refresh-button"
            onClick={refresh}
          />
        </div>
        )}
      </div>

      {(hasAnyFilter(cur) || localTags.length > 0) && (
        <ActiveFilterChips
          cur={cur}
          localTags={localTags}
          onClear={clearKey}
          onClearAll={clearAll}
        />
      )}
    </div>
  );
}
