import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import {
  addTag,
  getHostTagsSnapshot,
  getTagCatalogSnapshot,
  setHostTags,
  subscribe,
} from "../lib/localStore";

interface Props {
  hostId: number;
  onClose: () => void;
}

function subscribeAfterStoreWrite(cb: () => void) {
  return subscribe(() => {
    queueMicrotask(cb);
  });
}

export function TagEditor({ hostId, onClose }: Props) {
  const rootRef = useRef<HTMLDivElement>(null);
  const [draft, setDraft] = useState("");
  const catalog = useSyncExternalStore(
    subscribeAfterStoreWrite,
    getTagCatalogSnapshot,
    getTagCatalogSnapshot,
  );
  const hostTags = useSyncExternalStore(
    subscribeAfterStoreWrite,
    getHostTagsSnapshot,
    getHostTagsSnapshot,
  );
  const bound = new Set(hostTags[hostId] ?? []);

  useEffect(() => {
    const onMouseDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        onClose();
      }
    };
    document.addEventListener("mousedown", onMouseDown);
    return () => document.removeEventListener("mousedown", onMouseDown);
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
    const tag = draft.trim();
    if (!tag) return;

    addTag(tag);
    if (!bound.has(tag)) {
      setHostTags(hostId, [...bound, tag]);
    }
    setDraft("");
  }

  return (
    <div
      ref={rootRef}
      className="w-56 rounded-lg border border-border bg-surface shadow-panel overflow-hidden"
    >
      <div className="max-h-56 overflow-y-auto py-1">
        {catalog.length > 0 ? (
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
          <div className="px-3 py-2 text-xs text-fg-subtle">暂无标签</div>
        )}
      </div>
      <div className="border-t border-border p-2">
        <input
          aria-label="新建标签"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              commitDraft();
            }
          }}
          placeholder="+ 新建标签"
          className="w-full rounded border border-border bg-bg px-2 py-1 text-xs font-mono text-fg outline-none placeholder:text-fg-subtle focus:border-accent"
        />
      </div>
    </div>
  );
}
