import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { ArrowDown, Plus } from "lucide-react";
import {
  addTag,
  getHostTagsSnapshot,
  getTagCatalogSnapshot,
  setHostTags,
  subscribe,
  TAG_MAX_LEN,
} from "../lib/localStore";

interface Props {
  hostId: number;
  onClose: () => void;
}

export function TagEditor({ hostId, onClose }: Props) {
  const rootRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState("");
  const catalog = useSyncExternalStore(
    subscribe,
    getTagCatalogSnapshot,
    getTagCatalogSnapshot,
  );
  const hostTags = useSyncExternalStore(
    subscribe,
    getHostTagsSnapshot,
    getHostTagsSnapshot,
  );
  const bound = new Set(hostTags[hostId] ?? []);
  const isEmpty = catalog.length === 0;

  useEffect(() => {
    const onMouseDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        onClose();
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("mousedown", onMouseDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onMouseDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  function toggle(name: string) {
    const next = new Set(bound);
    if (next.has(name)) {
      next.delete(name);
    } else {
      next.add(name);
    }
    setHostTags(hostId, [...next]);
  }

  function commitDraft() {
    const tag = draft.trim().slice(0, TAG_MAX_LEN);
    if (!tag) return;

    addTag(tag);
    if (!bound.has(tag)) {
      setHostTags(hostId, [...bound, tag]);
    }
    setDraft("");
    inputRef.current?.focus();
  }

  const canCommit = draft.trim().length > 0;

  return (
    <div
      ref={rootRef}
      className="w-60 rounded-lg border border-border-strong bg-surface-2 shadow-glow overflow-hidden
                 ring-1 ring-black/30
                 before:content-[''] before:absolute before:inset-x-0 before:top-0 before:h-px
                 before:bg-gradient-to-r before:from-transparent before:via-accent/60 before:to-transparent
                 relative"
    >
      <div className="max-h-56 overflow-y-auto py-1">
        {!isEmpty ? (
          catalog.map((tag) => (
            <label
              key={tag}
              className="flex cursor-pointer items-center gap-2 px-3 py-1.5 text-sm text-fg-muted transition-colors hover:bg-surface-2 hover:text-fg"
            >
              <input
                type="checkbox"
                checked={bound.has(tag)}
                onChange={() => toggle(tag)}
                className="h-3.5 w-3.5 rounded border-border-strong accent-[var(--accent)]"
              />
              <span className="min-w-0 truncate font-mono">{tag}</span>
            </label>
          ))
        ) : (
          <div className="flex flex-col items-center gap-1 px-3 py-3 text-xs text-fg-subtle">
            <span>暂无标签</span>
            <ArrowDown
              size={14}
              strokeWidth={1.75}
              className="text-accent animate-pulse-breath"
              aria-hidden="true"
            />
            <span className="font-mono text-[10px] tracking-wide">在下方新建</span>
          </div>
        )}
      </div>
      <div className="border-t border-border p-2 flex items-center gap-1.5">
        <input
          ref={inputRef}
          aria-label="新建标签"
          value={draft}
          maxLength={TAG_MAX_LEN}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              commitDraft();
            }
          }}
          placeholder="+ 新建标签"
          className="flex-1 min-w-0 rounded border border-border bg-bg px-2 py-1 text-xs font-mono text-fg outline-none placeholder:text-fg-subtle focus:border-accent"
        />
        <button
          type="button"
          aria-label="确认新建"
          disabled={!canCommit}
          onClick={commitDraft}
          className="inline-flex h-6 w-6 items-center justify-center rounded border border-border bg-bg text-fg-subtle transition-colors hover:enabled:border-accent hover:enabled:text-accent disabled:opacity-40 disabled:cursor-not-allowed"
        >
          <Plus size={12} strokeWidth={2.2} />
        </button>
      </div>
    </div>
  );
}
