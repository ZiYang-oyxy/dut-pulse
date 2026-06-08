import { useMemo, useSyncExternalStore } from "react";
import { Link, Outlet, useLocation, useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Activity, BarChart3, LayoutDashboard, Settings as SettingsIcon } from "lucide-react";
import { Icon } from "./ui/Icon";
import { SummaryStrip } from "./SummaryStrip";
import { hostQueryParamsFromSearch } from "../lib/filters";
import { filterHostsByLocalTags } from "../lib/localTagFilter";
import { getFiltersSnapshot, getHostTagsSnapshot, subscribe } from "../lib/localStore";
import { listHosts } from "../lib/api";

export function Layout() {
  const loc = useLocation();
  const [sp] = useSearchParams();
  const storedFilters = useSyncExternalStore(subscribe, getFiltersSnapshot, getFiltersSnapshot);
  const hostTags = useSyncExternalStore(subscribe, getHostTagsSnapshot, getHostTagsSnapshot);
  const localTags = storedFilters?.localTags ?? [];
  const params = useMemo(() => hostQueryParamsFromSearch(sp), [sp]);
  const summaryParams = useMemo(() => ({ ...params, state: undefined }), [params]);
  const onDashboard = loc.pathname === "/";

  const hostsQ = useQuery({
    queryKey: ["hosts", summaryParams],
    queryFn: () => listHosts(summaryParams),
    enabled: onDashboard,
    placeholderData: keepPreviousData,
    refetchInterval: 30_000,
  });
  const summaryHosts = hostsQ.data
    ? filterHostsByLocalTags(hostsQ.data.hosts, localTags, hostTags)
    : localTags.length > 0
      ? []
      : undefined;

  const isActive = (path: string) =>
    path === "/" ? loc.pathname === "/" : loc.pathname.startsWith(path);

  function navCls(active: boolean) {
    return [
      "inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm transition-colors",
      active
        ? "bg-[rgba(6,182,212,.12)] text-accent border border-[rgba(6,182,212,.25)]"
        : "text-fg-muted hover:bg-surface-2 hover:text-fg border border-transparent",
    ].join(" ");
  }

  return (
    <div className="min-h-screen bg-bg text-fg max-w-[1440px] mx-auto">
      <header className="min-h-[72px] sticky top-0 z-30 backdrop-blur-md bg-surface/85 border-b border-border px-3 sm:px-5 py-2 flex items-center gap-2 sm:gap-4">
        <Link
          to="/"
          className="inline-flex items-center gap-2.5 sm:gap-3 shrink-0"
        >
          <span
            className="inline-flex items-center justify-center p-1.5 sm:p-2 rounded-lg border animate-heartbeat"
            style={{
              background: "rgba(0, 224, 164, 0.10)",
              borderColor: "rgba(0, 224, 164, 0.28)",
            }}
            aria-hidden="true"
          >
            <Activity
              className="w-5 h-5 sm:w-6 sm:h-6"
              style={{
                color: "var(--accent)",
                filter: "drop-shadow(0 0 6px rgba(0,224,164,.45))",
              }}
              strokeWidth={2.2}
            />
          </span>
          <span className="hidden sm:flex flex-col leading-tight">
            <span
              className="font-bold text-[17px] tracking-tight"
              style={{
                background:
                  "linear-gradient(90deg, var(--accent) 0%, var(--accent-2) 60%, #7BE9C9 100%)",
                WebkitBackgroundClip: "text",
                backgroundClip: "text",
                WebkitTextFillColor: "transparent",
              }}
            >
              DUT Pulse
            </span>
            <span className="text-[11px] text-fg-muted mt-0.5">
              测试机占用看板
            </span>
          </span>
        </Link>
        <nav className="flex items-center gap-1">
          <Link
            to="/"
            data-testid="nav-dashboard"
            className={navCls(isActive("/"))}
          >
            <Icon as={LayoutDashboard} size={14} />
            <span className="hidden sm:inline">仪表盘</span>
          </Link>
          <Link
            to="/insights"
            data-testid="nav-insights"
            className={navCls(isActive("/insights"))}
          >
            <Icon as={BarChart3} size={14} />
            <span className="hidden sm:inline">统计</span>
          </Link>
          <Link
            to="/settings"
            data-testid="nav-settings"
            className={navCls(isActive("/settings"))}
          >
            <Icon as={SettingsIcon} size={14} />
            <span className="hidden sm:inline">设置</span>
          </Link>
        </nav>
        <div className="ml-auto min-w-0 flex items-center">
          {onDashboard ? (
            <SummaryStrip hosts={summaryHosts} compact />
          ) : (
            <SummaryStrip compact />
          )}
        </div>
      </header>
      <main className="px-3 sm:px-5 pt-5 sm:pt-7 pb-3 sm:pb-4 space-y-3 sm:space-y-4">
        <Outlet />
      </main>
    </div>
  );
}
