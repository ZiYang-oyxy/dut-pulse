import { useEffect, useRef } from "react";
import { Copy, Download, X } from "lucide-react";
import { Icon } from "./ui/Icon";
import { useToast } from "./ui/Toast";

interface Props {
  open: boolean;
  loading?: boolean;
  markdown?: string;
  generatedTs?: number;
  onClose: () => void;
}

export function ReportDrawer({ open, loading, markdown, generatedTs, onClose }: Props) {
  const toast = useToast();
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    if (open) window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  async function copy() {
    if (!markdown) return;
    try {
      await navigator.clipboard.writeText(markdown);
      toast.success("周报已复制到剪贴板");
    } catch {
      toast.error("复制失败");
    }
  }

  function download() {
    if (!markdown) return;
    const blob = new Blob([markdown], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    const stamp = new Date((generatedTs ?? Date.now() / 1000) * 1000)
      .toISOString()
      .replace(/[:.]/g, "-");
    a.href = url;
    a.download = `dut-pulse-report-${stamp}.md`;
    a.click();
    URL.revokeObjectURL(url);
    toast.success("已下载");
  }

  return (
    <div
      className="fixed inset-0 z-40 flex"
      data-testid="report-drawer"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="ml-auto w-full max-w-3xl h-full bg-bg border-l border-border flex flex-col shadow-2xl">
        <div className="flex items-center gap-2 px-4 py-3 border-b border-border">
          <h3 className="text-base font-semibold">周报预览</h3>
          <div className="ml-auto flex items-center gap-1">
            <button
              type="button"
              onClick={copy}
              disabled={!markdown}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs hover:bg-surface-2 border border-border disabled:opacity-40"
              data-testid="report-copy"
            >
              <Icon as={Copy} size={12} /> 复制
            </button>
            <button
              type="button"
              onClick={download}
              disabled={!markdown}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs hover:bg-surface-2 border border-border disabled:opacity-40"
              data-testid="report-download"
            >
              <Icon as={Download} size={12} /> 下载 .md
            </button>
            <button
              type="button"
              onClick={onClose}
              className="inline-flex items-center justify-center p-1 rounded-md hover:bg-surface-2"
              aria-label="关闭"
              data-testid="report-close"
            >
              <Icon as={X} size={14} />
            </button>
          </div>
        </div>
        <div ref={ref} className="flex-1 overflow-auto px-4 py-3">
          {loading ? (
            <div className="text-fg-muted text-sm py-8 text-center">生成中…</div>
          ) : (
            <pre
              data-testid="report-markdown"
              className="whitespace-pre-wrap font-mono text-[12px] leading-relaxed text-fg"
            >
              {markdown ?? ""}
            </pre>
          )}
        </div>
      </div>
    </div>
  );
}
