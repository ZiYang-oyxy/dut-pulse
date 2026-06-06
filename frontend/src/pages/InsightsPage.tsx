import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { Download } from "lucide-react";
import { Icon } from "../components/ui/Icon";
import { SegmentedControl } from "../components/ui/SegmentedControl";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { InsightsSummary } from "../components/InsightsSummary";
import { HeatmapWeekHour } from "../components/HeatmapWeekHour";
import { UtilizationTable } from "../components/UtilizationTable";
import { ReportDrawer } from "../components/ReportDrawer";
import {
  getInsightsHeatmap,
  getInsightsReport,
  getInsightsUtilization,
} from "../lib/api";
import type { InsightsParams, Window } from "../types";

const WINDOW_OPTS: ReadonlyArray<{ value: Window; label: string }> = [
  { value: "24h", label: "24h" },
  { value: "7d", label: "7d" },
  { value: "30d", label: "30d" },
];

function paramsFromSearch(sp: URLSearchParams): InsightsParams {
  const w = sp.get("window");
  return {
    window: (w === "24h" || w === "7d" || w === "30d" ? w : "7d") as Window,
    category: sp.get("category") || undefined,
    group: sp.get("group") || undefined,
    tag: sp.get("tag") || undefined,
    q: sp.get("q") || undefined,
  };
}

export default function InsightsPage() {
  const [sp, setSp] = useSearchParams();
  const params = paramsFromSearch(sp);
  const window = params.window ?? "7d";

  const utilQ = useQuery({
    queryKey: ["insights-util", params],
    queryFn: () => getInsightsUtilization(params),
  });
  const heatQ = useQuery({
    queryKey: ["insights-heat", params],
    queryFn: () => getInsightsHeatmap(params),
  });

  const [drawerOpen, setDrawerOpen] = useState(false);
  const reportQ = useQuery({
    queryKey: ["insights-report", params],
    queryFn: () => getInsightsReport(params),
    enabled: drawerOpen,
  });

  function setWindow(w: Window) {
    const next = new URLSearchParams(sp);
    next.set("window", w);
    setSp(next, { replace: true });
  }

  const err = utilQ.error || heatQ.error;

  return (
    <div data-testid="page-insights" className="space-y-3 sm:space-y-4">
      <div className="flex items-center gap-2 sm:gap-3 flex-wrap">
        <h2 className="text-xl font-semibold">Insights · 复盘视图</h2>
        <span className="text-fg-muted text-xs">
          展示窗口内的占用率、时段热力与导出周报
        </span>
        <div className="ml-auto flex items-center gap-2">
          <SegmentedControl
            ariaLabel="时间窗口"
            value={window}
            options={WINDOW_OPTS}
            onChange={setWindow}
            data-testid="insights-window"
            optionTestId={(v) => `insights-window-${v}`}
          />
          <button
            type="button"
            onClick={() => setDrawerOpen(true)}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-border text-sm hover:bg-surface-2"
            data-testid="insights-export"
          >
            <Icon as={Download} size={14} /> 导出周报
          </button>
        </div>
      </div>

      {err && (
        <ErrorBanner
          message={`生成 Insights 失败: ${(err as Error).message}`}
          onRetry={() => {
            utilQ.refetch();
            heatQ.refetch();
          }}
        />
      )}

      <InsightsSummary
        summary={utilQ.data?.summary}
        loading={utilQ.isLoading}
      />

      <HeatmapWeekHour
        cells={heatQ.data?.cells ?? []}
        tz={heatQ.data?.tz ?? "Asia/Shanghai"}
        loading={heatQ.isLoading}
      />

      <UtilizationTable
        rows={utilQ.data?.rows ?? []}
        loading={utilQ.isLoading}
      />

      <ReportDrawer
        open={drawerOpen}
        loading={reportQ.isLoading}
        markdown={reportQ.data?.markdown}
        generatedTs={reportQ.data?.generated_ts}
        onClose={() => setDrawerOpen(false)}
      />
    </div>
  );
}
