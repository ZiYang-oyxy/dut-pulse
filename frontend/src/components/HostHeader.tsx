import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Copy, RefreshCw } from "lucide-react";
import type { HostInfo } from "../types";
import { ApiError, sampleNow } from "../lib/api";
import { Button } from "./ui/Button";
import { StateBadge } from "./ui/StateBadge";
import { useToast } from "./ui/Toast";

interface Props {
  host: HostInfo;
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

export function HostHeader({ host }: Props) {
  const qc = useQueryClient();
  const toast = useToast();
  const m = useMutation({
    mutationFn: () => sampleNow(host.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["host", host.id] });
      qc.invalidateQueries({ queryKey: ["hosts"] });
      qc.invalidateQueries({ queryKey: ["summary"] });
      toast.success("已触发立即采样");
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

  const hasMeta = host.category || host.group || host.tags.length > 0;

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
          <StateBadge state={host.state} stale={host.stale} />
        </div>
        <div className="mt-2 font-mono text-[13px] text-fg-muted truncate">
          {host.ssh_target}
        </div>
        {hasMeta && (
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
                className="font-mono text-[10px] text-fg-muted px-1 py-px rounded-sm bg-surface-2"
              >
                #{t}
              </span>
            ))}
          </div>
        )}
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
