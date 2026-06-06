import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Check, ChevronDown, Search, X } from "lucide-react";

export interface MultiSelectOption {
  value: string;
  label: string;
}

interface Props {
  value: string[];
  options: MultiSelectOption[];
  onChange: (next: string[]) => void;
  placeholder: string;
  ariaLabel: string;
  testId?: string;
  searchable?: boolean;
  disabled?: boolean;
  className?: string;
}

export function MultiSelect({
  value,
  options,
  onChange,
  placeholder,
  ariaLabel,
  testId,
  searchable = true,
  disabled = false,
  className = "",
}: Props) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const containerRef = useRef<HTMLDivElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);

  const filtered = useMemo(() => {
    const t = search.trim().toLowerCase();
    if (!t) return options;
    return options.filter(
      (o) => o.label.toLowerCase().includes(t) || o.value.toLowerCase().includes(t),
    );
  }, [options, search]);

  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
        setSearch("");
      }
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [open]);

  useEffect(() => {
    if (open && searchable) searchInputRef.current?.focus();
  }, [open, searchable]);

  const toggle = useCallback(
    (v: string) => {
      onChange(value.includes(v) ? value.filter((x) => x !== v) : [...value, v]);
    },
    [value, onChange],
  );

  const clear = useCallback(
    (e: React.MouseEvent | React.KeyboardEvent) => {
      e.stopPropagation();
      onChange([]);
    },
    [onChange],
  );

  // 约定:value=[] 表示「全部」。点击「全部」按钮清空选择并关闭面板。
  const selectAllAndClose = useCallback(() => {
    onChange([]);
    setOpen(false);
    setSearch("");
  }, [onChange]);

  const onKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        setSearch("");
      } else if (e.key === "Enter" && !open) {
        setOpen(true);
      }
    },
    [open],
  );

  const display = useMemo(() => {
    if (value.length === 0) return placeholder;
    if (value.length === 1) {
      const opt = options.find((o) => o.value === value[0]);
      return opt?.label ?? value[0];
    }
    return `已选 ${value.length} 个`;
  }, [value, options, placeholder]);

  const isAll = value.length === 0;

  return (
    <div
      ref={containerRef}
      data-testid={testId ?? `multi-select-${ariaLabel}`}
      className={`relative ${className}`}
      onKeyDown={onKeyDown}
    >
      <div
        role="button"
        tabIndex={disabled ? -1 : 0}
        data-testid="multi-select-trigger"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        aria-disabled={disabled}
        onClick={() => !disabled && setOpen(!open)}
        onKeyDown={(e) => {
          if (!disabled && (e.key === "Enter" || e.key === " ")) {
            e.preventDefault();
            setOpen(!open);
          }
        }}
        className={`flex items-center justify-between gap-1.5 w-full min-w-0
                    bg-bg border border-border rounded-md px-2.5 h-[34px] text-sm
                    text-fg transition-colors outline-none
                    hover:border-border-strong
                    focus:border-accent focus:shadow-[0_0_0_2px_var(--accent-glow)]
                    ${disabled ? "opacity-50 cursor-not-allowed" : "cursor-pointer"}
                    ${!isAll ? "border-border-strong" : ""}`}
      >
        <span
          className={`truncate font-mono ${isAll ? "text-fg-subtle" : "text-fg"}`}
        >
          {display}
        </span>
        <span className="flex items-center gap-1 shrink-0">
          {!isAll && (
            <button
              type="button"
              data-testid="multi-select-clear"
              onClick={clear}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  clear(e);
                }
              }}
              className="p-0.5 hover:bg-surface-2 rounded transition-colors
                         focus:outline-none focus:ring-1 focus:ring-accent"
              aria-label="清空"
            >
              <X size={12} className="text-fg-subtle hover:text-fg" />
            </button>
          )}
          <ChevronDown
            size={14}
            className={`text-fg-subtle transition-transform ${open ? "rotate-180" : ""}`}
          />
        </span>
      </div>

      {open && (
        <div
          role="listbox"
          aria-multiselectable="true"
          className="absolute z-50 mt-1 min-w-full w-max bg-surface
                     border border-border rounded-md shadow-panel
                     max-h-[280px] flex flex-col"
        >
          {searchable && (
            <div className="p-2 border-b border-border shrink-0">
              <div className="relative">
                <Search
                  size={12}
                  className="absolute left-2 top-1/2 -translate-y-1/2 text-fg-subtle"
                />
                <input
                  ref={searchInputRef}
                  data-testid="multi-select-search"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="搜索"
                  className="w-full pl-7 pr-2 py-1 text-xs font-mono
                             bg-bg text-fg rounded
                             border border-border outline-none
                             focus:border-accent placeholder:text-fg-subtle"
                />
              </div>
            </div>
          )}
          <div className="overflow-y-auto py-1 flex-1">
            {!search.trim() && (
              <button
                type="button"
                role="option"
                data-testid="multi-select-all"
                aria-selected={isAll}
                onClick={selectAllAndClose}
                className={`w-full flex items-center gap-2 px-3 py-1.5 text-sm text-left transition-colors
                            ${isAll ? "bg-[rgba(0,224,164,.10)] text-accent" : "text-fg-muted hover:bg-surface-2"}`}
              >
                <span
                  className={`w-3.5 h-3.5 rounded border flex items-center justify-center shrink-0
                              ${isAll ? "bg-accent border-accent" : "border-border-strong"}`}
                >
                  {isAll && <Check size={10} className="text-bg" />}
                </span>
                <span className="truncate">{placeholder}</span>
              </button>
            )}
            {!search.trim() && <div className="h-px bg-border mx-2 my-1" />}
            {filtered.length > 0 ? (
              filtered.map((o) => {
                const sel = value.includes(o.value);
                return (
                  <button
                    key={o.value}
                    type="button"
                    role="option"
                    data-testid={`multi-select-option-${o.value}`}
                    aria-selected={sel}
                    onClick={() => toggle(o.value)}
                    className={`w-full flex items-center gap-2 px-3 py-1.5 text-sm text-left transition-colors
                                ${sel ? "bg-[rgba(0,224,164,.10)] text-accent" : "text-fg-muted hover:bg-surface-2"}`}
                  >
                    <span
                      className={`w-3.5 h-3.5 rounded border flex items-center justify-center shrink-0
                                  ${sel ? "bg-accent border-accent" : "border-border-strong"}`}
                    >
                      {sel && <Check size={10} className="text-bg" />}
                    </span>
                    <span className="truncate">{o.label}</span>
                  </button>
                );
              })
            ) : (
              <div className="px-3 py-3 text-xs text-fg-subtle text-center">无结果</div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
