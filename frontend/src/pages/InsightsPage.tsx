import { useState, useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { Download } from "lucide-react";
import { Icon } from "../components/ui/Icon";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { FilterBar } from "../components/FilterBar";
import { InsightsSummary } from "../components/InsightsSummary";
import { HeatmapWeekHour } from "../components/HeatmapWeekHour";
import { UtilizationTable } from "../components/UtilizationTable";
import { ReportDrawer } from "../components/ReportDrawer";
import {
  getFacets,
  getInsightsHeatmap,
  getInsightsReport,
  getInsightsUtilization,
} from "../lib/api";
import { paramsFromSearch } from "../lib/filters";
import type { InsightsParams } from "../types";

export default function InsightsPage() {
  const [sp] = useSearchParams();
  // 共用 paramsFromSearch — 默认 window 走 7d(Insights 复盘视角)
  const cur = paramsFromSearch(sp, { defaultWindow: "7d" });

  const facetsQ = useQuery({ queryKey: ["facets"], queryFn: getFacets });

  const insightsParams = useMemo<InsightsParams>(
    () => ({
      window: cur.window,
      category: cur.category,
      group: cur.group,
      tag: cur.tag,
      q: cur.q,
    }),
    [cur.window, cur.category, cur.group, cur.tag, cur.q],
  );

  const utilQ = useQuery({
    queryKey: ["insights-util", insightsParams],
    queryFn: () => getInsightsUtilization(insightsParams),
  });
  const heatQ = useQuery({
    queryKey: ["insights-heat", insightsParams],
    queryFn: () => getInsightsHeatmap(insightsParams),
  });

  const [drawerOpen, setDrawerOpen] = useState(false);
  const reportQ = useQuery({
    queryKey: ["insights-report", insightsParams],
    queryFn: () => getInsightsReport(insightsParams),
    enabled: drawerOpen,
  });

  const err = utilQ.error || heatQ.error;

  const categoryOptions = useMemo(
    () => (facetsQ.data?.categories ?? []).map((c) => ({ value: c, label: c })),
    [facetsQ.data?.categories],
  );
  const groupOptions = useMemo(
    () => (facetsQ.data?.groups ?? []).map((g) => ({ value: g, label: g })),
    [facetsQ.data?.groups],
  );
  const tagOptions = useMemo(
    () => (facetsQ.data?.tags ?? []).map((t) => ({ value: t, label: t })),
    [facetsQ.data?.tags],
  );

  return (
    <div data-testid="page-insights" className="space-y-3 sm:space-y-4">
      <div className="flex items-center gap-2 sm:gap-3 flex-wrap">
        <h2 className="text-xl font-semibold">Insights · 复盘视图</h2>
        <span className="text-fg-muted text-xs">
          展示窗口内的占用率、时段热力与导出周报
        </span>
        <div className="ml-auto">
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

      <FilterBar
        categoryOptions={categoryOptions}
        groupOptions={groupOptions}
        tagOptions={tagOptions}
        hideState
        hideRefresh
        defaultWindow="7d"
      />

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
