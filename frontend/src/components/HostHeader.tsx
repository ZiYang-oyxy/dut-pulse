import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Copy, Pencil, RefreshCw } from "lucide-react";
import type { HostInfo, HostOverlay } from "../types";
import { ApiError, sampleNow } from "../lib/api";
import { Button } from "./ui/Button";
import { Icon } from "./ui/Icon";
import { StateBadge } from "./ui/StateBadge";
import { TagEditor } from "./TagEditor";
import { useToast } from "./ui/Toast";

interface Props {
  host: HostInfo;
  overlay?: HostOverlay;
}

async function copyText(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return;
    } catch {
      // Fall through for HTTP/IP deployments where Clipboard API may be blocked.
    }
  }

  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.top = "-9999px";
  document.body.appendChild(textarea);
  textarea.select();
  textarea.setSelectionRange(0, text.length);

  try {
    if (!document.execCommand("copy")) throw new Error("copy command failed");
  } finally {
    textarea.remove();
  }
}

// 内联标签编辑入口：紧跟在 host meta 行的标签 chip 之后,点击展开 popover。
// 与列表行 LocalTagsCell 共用 TagEditor —— 详情页不再常驻 TagEditor。
function TagEditButton({ hostId }: { hostId: number }) {
  const [editing, setEditing] = useState(false);
  const wrapRef = useRef<HTMLSpanElement>(null);

  // 与 TagEditor 自己的 click-outside 重叠，但放在外层是为了让 popover 容器随按钮自然定位。
  // popover 内部已经处理 esc / 外部点击关闭，这里只负责开关。
  useEffect(() => {
    if (!editing) return;
    const onDoc = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setEditing(false);
      }
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [editing]);

  return (
    <span ref={wrapRef} className="relative inline-flex items-center">
      <button
        type="button"
        data-testid={`tag-edit-${hostId}`}
        aria-label="编辑标签"
        onClick={() => setEditing((v) => !v)}
        className="inline-flex h-6 items-center gap-1 rounded border border-border bg-bg/40 px-1.5
                   font-mono text-[10px] uppercase tracking-[0.12em] text-fg-subtle transition-colors
                   hover:border-accent hover:text-accent
                   focus:outline-none focus-visible:ring-1 focus-visible:ring-accent/50"
      >
        <Icon as={Pencil} size={10} />
        <span>编辑标签</span>
      </button>
      {editing && (
        <span
          data-testid="tag-editor"
          onMouseDown={(e) => e.stopPropagation()}
          onClick={(e) => e.stopPropagation()}
          onKeyDown={(e) => e.stopPropagation()}
          className="absolute left-0 top-full z-[90] mt-1"
        >
          <TagEditor hostId={hostId} onClose={() => setEditing(false)} />
        </span>
      )}
    </span>
  );
}

export function HostHeader({ host, overlay }: Props) {
  const qc = useQueryClient();
  const toast = useToast();
  const m = useMutation({
    mutationFn: () => sampleNow(host.id),
    onSuccess: async () => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["host", host.id] }),
        qc.invalidateQueries({ queryKey: ["hosts"] }),
        qc.invalidateQueries({ queryKey: ["summary"] }),
      ]);
      toast.success("采样已完成");
    },
    onError: (err) => {
      const msg =
        err instanceof ApiError
          ? `${err.status}`
          : (err as Error).message ?? "unknown";
      toast.error(`采样失败 · ${msg}`);
    },
  });

  async function copySsh() {
    try {
      await copyText(host.ssh_target);
      toast.success("SSH 已复制");
    } catch {
      toast.error("复制失败");
    }
  }

  // 详情页 meta 行始终展示（标签可能为空，但提供编辑入口仍有价值）
  return (
    <div
      data-testid="host-header"
      className="bg-surface border border-border rounded-lg p-4 shadow-panel flex items-start gap-4"
    >
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-3 flex-wrap">
          <h2 className="font-mono text-[28px] font-semibold osc-glow tracking-tight leading-none">
            {host.hostname}
          </h2>
          <StateBadge state={host.state} stale={host.stale} overlay={overlay} />
        </div>
        <div className="mt-2 font-mono text-[13px] text-fg-muted truncate">
          {host.ssh_target}
        </div>
        <div
          data-testid="host-header-meta"
          className="mt-2 flex flex-wrap items-center gap-1.5"
        >
          {host.category && (
            <span
              className="inline-block px-1.5 py-0.5 rounded-sm font-mono text-[11px]
                         bg-surface-2 text-fg-muted"
            >
              类型: {host.category}
            </span>
          )}
          {host.group && (
            <span
              className="inline-block px-1.5 py-0.5 rounded-sm font-mono text-[11px]
                         bg-[rgba(108,155,210,.12)] border border-[rgba(108,155,210,.35)] text-[#A8C4E8]"
            >
              分组: {host.group}
            </span>
          )}
          {host.tags.map((t) => (
            <span
              key={t}
              className="font-mono text-[10px] px-1 py-px rounded-sm
                         bg-[rgba(224,184,112,.10)] border border-[rgba(224,184,112,.35)] text-[#E0B870]"
            >
              <span className="text-accent">#</span>
              {t}
            </span>
          ))}
          <TagEditButton hostId={host.id} />
        </div>
        {host.notes && (
          <div className="mt-3 border-l-2 border-border pl-3 text-sm text-fg-muted">
            {host.notes}
          </div>
        )}
      </div>
      <div className="flex flex-col gap-2 shrink-0">
        <Button
          data-testid="copy-ssh-btn"
          variant="primary"
          icon={Copy}
          onClick={copySsh}
        >
          复制 SSH
        </Button>
        <Button
          data-testid="sample-now-btn"
          variant="secondary"
          icon={RefreshCw}
          loading={m.isPending}
          onClick={() => m.mutate()}
        >
          {m.isPending ? "采样中…" : "立即采样"}
        </Button>
      </div>
    </div>
  );
}
