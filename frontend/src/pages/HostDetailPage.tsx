import { useQuery } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { ApiError, getHost } from "../lib/api";
import { getHostTagsSnapshot, subscribe } from "../lib/localStore";
import type { Window } from "../types";
import { DecisionPanel } from "../components/DecisionPanel";
import { HostHeader } from "../components/HostHeader";
import { KpiGrid } from "../components/KpiGrid";
import { StateTimeline } from "../components/StateTimeline";
import { SessionTable } from "../components/SessionTable";
import { TagEditor } from "../components/TagEditor";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { Skeleton } from "../components/ui/Skeleton";

const WINDOWS: Window[] = ["24h", "7d", "30d"];

// 把 react-query 的错误对象翻译成运维易读的中文文案(P2-10)。
// - 404:主机 ID 不存在或被禁用;给出明确的"未找到"提示而非 HTTP 码
// - 5xx:服务端临时不可用,引导稍后重试
// - 其他 ApiError:仍显示原状态码,便于排查
// - 非 ApiError(网络/类型错误等):透传 message
function hostErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 404) return "未找到该主机";
    if (err.status >= 500) return "服务暂时不可用,请稍后重试";
    return `host api ${err.status}`;
  }
  return (err as Error).message;
}

export default function HostDetailPage() {
  const { id } = useParams();
  const [sp, setSp] = useSearchParams();
  const win = (WINDOWS.includes(sp.get("window") as Window)
    ? sp.get("window")
    : "7d") as Window;

  const hostId = Number(id);
  const hostTags = useSyncExternalStore(subscribe, getHostTagsSnapshot, getHostTagsSnapshot);
  const q = useQuery({
    queryKey: ["host", hostId, win],
    queryFn: () => getHost(hostId, win),
    enabled: !Number.isNaN(hostId),
    refetchInterval: 30_000,
  });

  function setWindow(w: Window) {
    setSp(
      (p) => {
        p.set("window", w);
        return p;
      },
      { replace: true },
    );
  }

  return (
    <div data-testid="page-host-detail" className="space-y-4">
      {q.isError && (
        <ErrorBanner
          message={hostErrorMessage(q.error)}
          onRetry={() => q.refetch()}
        />
      )}
      {q.isLoading && (
        <div data-testid="detail-loading" className="space-y-4">
          <Skeleton className="h-20 w-full rounded-lg" />
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-20 rounded-lg" />
            ))}
          </div>
          <Skeleton className="h-32 w-full rounded-lg" />
        </div>
      )}
      {q.data && (
        <>
          <HostHeader host={{ ...q.data.host, tags: hostTags[q.data.host.id] ?? [] }} />
          <div data-testid="tag-editor" className="mt-2">
            <TagEditor hostId={q.data.host.id} onClose={() => {}} />
          </div>
          <DecisionPanel
            reasons={q.data.reasons ?? []}
            state={q.data.host.state}
          />
          <KpiGrid kpi={q.data.kpi} window={win} />
          <StateTimeline
            segments={q.data.timeline}
            buckets={q.data.buckets}
            window={win}
            onWindowChange={setWindow}
          />
          <SessionTable sessions={q.data.sessions} />
        </>
      )}
    </div>
  );
}
