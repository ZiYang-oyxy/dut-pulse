import { useMemo, useSyncExternalStore } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { ApiError, getFacets, listHosts } from "../lib/api";
import { hostQueryParamsFromSearch } from "../lib/filters";
import { getFiltersSnapshot, getHostTagsSnapshot, subscribe } from "../lib/localStore";
import { FilterBar } from "../components/FilterBar";
import { HostTable } from "../components/HostTable";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import type { MultiSelectOption } from "../components/ui/MultiSelect";
import type { HostListItem } from "../types";

function toOptions(values: string[]): MultiSelectOption[] {
  return values.map((v) => ({ value: v, label: v }));
}

function filterByLocalTags(hosts: HostListItem[], localTags: string[], hostTags: Record<number, string[]>) {
  if (localTags.length === 0) return hosts;
  return hosts.filter((host) => {
    const tags = hostTags[host.id] ?? [];
    return localTags.every((tag) => tags.includes(tag));
  });
}

export default function DashboardPage() {
  const [sp] = useSearchParams();
  const storedFilters = useSyncExternalStore(subscribe, getFiltersSnapshot, getFiltersSnapshot);
  const hostTags = useSyncExternalStore(subscribe, getHostTagsSnapshot, getHostTagsSnapshot);
  const localTags = storedFilters?.localTags ?? [];
  const params = useMemo(() => {
    const next = hostQueryParamsFromSearch(sp);
    if (localTags.length > 0) return { ...next, limit: 10000 };
    return next;
  }, [sp, localTags]);

  const q = useQuery({
    queryKey: ["hosts", params],
    queryFn: () => listHosts(params),
    refetchInterval: 30_000,
    // 切换过滤时保留旧数据,避免「闪屏」—— 否则新 queryKey 第一次取数时
    // isLoading=true,会瞬间渲染空表再恢复。
    placeholderData: keepPreviousData,
  });

  // facets 与过滤解耦 —— 始终是全集,避免选了一个值后其他选项消失。
  const facetsQ = useQuery({
    queryKey: ["facets"],
    queryFn: getFacets,
    refetchInterval: 60_000,
    staleTime: 30_000,
  });
  const facets = facetsQ.data ?? { categories: [], groups: [], tags: [] };

  const categoryOptions = useMemo(() => toOptions(facets.categories), [facets.categories]);
  const groupOptions = useMemo(() => toOptions(facets.groups), [facets.groups]);
  const tagOptions = useMemo(() => toOptions(facets.tags), [facets.tags]);
  const hosts = q.data ? filterByLocalTags(q.data.hosts, localTags, hostTags) : [];

  return (
    <div data-testid="page-dashboard" className="space-y-4">
      <FilterBar
        categoryOptions={categoryOptions}
        groupOptions={groupOptions}
        tagOptions={tagOptions}
      />
      {q.isError && (
        <ErrorBanner
          message={
            q.error instanceof ApiError
              ? `hosts api ${q.error.status}`
              : (q.error as Error).message
          }
          onRetry={() => q.refetch()}
        />
      )}
      {q.isLoading ? (
        <HostTable hosts={[]} loading />
      ) : q.data ? (
        <HostTable hosts={hosts} />
      ) : null}
    </div>
  );
}
