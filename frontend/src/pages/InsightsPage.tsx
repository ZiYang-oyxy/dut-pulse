import { useState, useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { Download } from "lucide-react";
import { Icon } from "../components/ui/Icon";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { FilterBar } from "../components/FilterBar";
import { InsightsSummary } from "../components/InsightsSummary";
import { StateDistributionBar } from "../components/StateDistributionBar";
import { HeatmapWeekHour } from "../components/HeatmapWeekHour";
import { CalendarHeatmap } from "../components/CalendarHeatmap";
import { TrendLineChart } from "../components/TrendLineChart";
import { TopUsersList } from "../components/TopUsersList";
import { UtilizationTable } from "../components/UtilizationTable";
import { ReportDrawer } from "../components/ReportDrawer";
import {
  getFacets,
  getInsightsDaily,
  getInsightsHeatmap,
  getInsightsReport,
  getInsightsUtilization,
} from "../lib/api";
import { paramsFromSearch } from "../lib/filters";
import type { InsightsParams } from "../types";

interface SectionHeaderProps {
  title: string;
  hint: string;
  testId: string;
}

function SectionHeader({ title, hint, testId }: SectionHeaderProps) {
  return (
    <div
      className="flex items-baseline gap-2 mt-1"
      data-testid={`section-${testId}`}
    >
      <h3 className="text-base font-semibold text-fg">{title}</h3>
      <span className="text-[11px] text-fg-muted">{hint}</span>
      <div className="flex-1 border-b border-border ml-1" />
    </div>
  );
}

export default function InsightsPage() {
  const [sp] = useSearchParams();
  // facet 过滤(category/group/tag/q)穿到所有视图;窗口由各 section 自定
  const cur = paramsFromSearch(sp, { defaultWindow: "7d" });

  const facetsQ = useQuery({ queryKey: ["facets"], queryFn: getFacets });

  // 三个固定窗口的参数 — facet 共享、window 各异
  const baseFacets = useMemo(
    () => ({
      category: cur.category,
      group: cur.group,
      tag: cur.tag,
      q: cur.q,
    }),
    [cur.category, cur.group, cur.tag, cur.q],
  );
  const params7d = useMemo<InsightsParams>(
    () => ({ ...baseFacets, window: "7d" }),
    [baseFacets],
  );
  const params30d = useMemo<InsightsParams>(
    () => ({ ...baseFacets, window: "30d" }),
    [baseFacets],
  );

  const utilQ = useQuery({
    queryKey: ["insights-util", params7d],
    queryFn: () => getInsightsUtilization(params7d),
  });
  const heatQ = useQuery({
    queryKey: ["insights-heat", params7d],
    queryFn: () => getInsightsHeatmap(params7d),
  });
  const dailyQ = useQuery({
    queryKey: ["insights-daily", params30d],
    queryFn: () => getInsightsDaily(params30d),
  });

  const [drawerOpen, setDrawerOpen] = useState(false);
  const reportQ = useQuery({
    queryKey: ["insights-report", params7d],
    queryFn: () => getInsightsReport(params7d),
    enabled: drawerOpen,
  });

  const err = utilQ.error || heatQ.error || dailyQ.error;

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
        <h2 className="text-xl font-semibold">统计视图</h2>
        <span className="text-fg-muted text-xs">
          多视角看池子的负载、节律、趋势与重度使用者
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
        hideWindow
        defaultWindow="7d"
      />

      {err && (
        <ErrorBanner
          message={`生成 Insights 失败: ${(err as Error).message}`}
          onRetry={() => {
            utilQ.refetch();
            heatQ.refetch();
            dailyQ.refetch();
          }}
        />
      )}

      {/* §1 全池摘要 — 7d */}
      <SectionHeader
        title="全池摘要"
        hint="过去 7 天 · 池子整体在做什么"
        testId="overview"
      />
      <InsightsSummary
        summary={utilQ.data?.summary}
        loading={utilQ.isLoading}
      />
      <StateDistributionBar
        summary={utilQ.data?.summary}
        loading={utilQ.isLoading}
      />

      {/* §2 周节律 — 7d */}
      <SectionHeader
        title="周节律"
        hint="过去 7 天 · 哪些时段更紧张"
        testId="rhythm"
      />
      <HeatmapWeekHour
        cells={heatQ.data?.cells ?? []}
        tz={heatQ.data?.tz ?? "Asia/Shanghai"}
        loading={heatQ.isLoading}
      />

      {/* §3 长期视角 — 30d:lg 起左右并排,小屏单列 */}
      <SectionHeader
        title="长期视角"
        hint="过去 30 天 · 趋势与日历"
        testId="long-term"
      />
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 sm:gap-4 items-stretch">
        <TrendLineChart
          days={dailyQ.data?.days ?? []}
          loading={dailyQ.isLoading}
        />
        <CalendarHeatmap
          days={dailyQ.data?.days ?? []}
          loading={dailyQ.isLoading}
        />
      </div>

      {/* §4 主力使用者 + §5 利用率排行 — 7d:lg 起 1:2 并排,小屏单列 */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3 sm:gap-4 items-start">
        <div className="lg:col-span-1 space-y-3 sm:space-y-4">
          <SectionHeader
            title="主力使用者"
            hint="过去 7 天 · 累计 session 时长"
            testId="users"
          />
          <TopUsersList
            users={utilQ.data?.top_users ?? []}
            loading={utilQ.isLoading}
          />
        </div>
        <div className="lg:col-span-2 space-y-3 sm:space-y-4">
          <SectionHeader
            title="利用率排行"
            hint="过去 7 天 · 每台主机一行"
            testId="ranking"
          />
          <UtilizationTable
            rows={utilQ.data?.rows ?? []}
            loading={utilQ.isLoading}
          />
        </div>
      </div>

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
