import type {
  FacetsResponse,
  HostDetail,
  HostListResponse,
  InsightsDailyResponse,
  InsightsHeatmapResponse,
  InsightsParams,
  InsightsReportResponse,
  InsightsUtilizationResponse,
  ListHostsParams,
  SampleNowResponse,
  Settings,
  SummaryResponse,
  Window,
} from "../types";

export class ApiError extends Error {
  constructor(public status: number, public body: unknown) {
    super(`api ${status}`);
  }
}

async function request<T>(input: string, init?: RequestInit): Promise<T> {
  const res = await fetch(input, {
    headers: { "content-type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    let body: unknown;
    try { body = await res.json(); } catch { body = await res.text(); }
    throw new ApiError(res.status, body);
  }
  return res.json() as Promise<T>;
}

export function getSummary(): Promise<SummaryResponse> {
  return request<SummaryResponse>("/api/summary");
}

export function getFacets(): Promise<FacetsResponse> {
  return request<FacetsResponse>("/api/facets");
}

export function listHosts(p: ListHostsParams = {}): Promise<HostListResponse> {
  const q = new URLSearchParams();
  if (p.category && p.category.length > 0) {
    for (const c of p.category) q.append("category", c);
  }
  if (p.group && p.group.length > 0) {
    for (const g of p.group) q.append("group", g);
  }
  if (p.tag && p.tag.length > 0) {
    for (const t of p.tag) q.append("tag", t);
  }
  if (p.state && p.state.length > 0) {
    for (const s of p.state) q.append("state", s);
  }
  if (p.q) q.set("q", p.q);
  if (p.window) q.set("window", p.window);
  if (p.limit != null) q.set("limit", String(p.limit));
  if (p.offset != null) q.set("offset", String(p.offset));
  const qs = q.toString();
  return request<HostListResponse>("/api/hosts" + (qs ? `?${qs}` : ""));
}

export function getHost(id: number, window: Window = "7d"): Promise<HostDetail> {
  return request<HostDetail>(`/api/hosts/${id}?window=${window}`);
}

export function getSettings(): Promise<Settings> {
  return request<Settings>("/api/settings");
}

export function patchSettings(patch: Partial<Settings>): Promise<Settings> {
  return request<Settings>("/api/settings", {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

export function sampleNow(id: number): Promise<SampleNowResponse> {
  return request<SampleNowResponse>(`/api/hosts/${id}/sample-now`, {
    method: "POST",
  });
}

function insightsQuery(p: InsightsParams): string {
  const q = new URLSearchParams();
  if (p.window) q.set("window", p.window);
  if (p.category) for (const c of p.category) q.append("category", c);
  if (p.group) for (const g of p.group) q.append("group", g);
  if (p.tag) for (const t of p.tag) q.append("tag", t);
  if (p.q) q.set("q", p.q);
  const qs = q.toString();
  return qs ? `?${qs}` : "";
}

export function getInsightsUtilization(
  p: InsightsParams = {},
): Promise<InsightsUtilizationResponse> {
  return request<InsightsUtilizationResponse>(
    "/api/insights/utilization" + insightsQuery(p),
  );
}

export function getInsightsHeatmap(
  p: InsightsParams = {},
): Promise<InsightsHeatmapResponse> {
  return request<InsightsHeatmapResponse>("/api/insights/heatmap" + insightsQuery(p));
}

export function getInsightsReport(
  p: InsightsParams = {},
): Promise<InsightsReportResponse> {
  return request<InsightsReportResponse>("/api/insights/report" + insightsQuery(p));
}

export function getInsightsDaily(
  p: InsightsParams = {},
): Promise<InsightsDailyResponse> {
  return request<InsightsDailyResponse>("/api/insights/daily" + insightsQuery(p));
}
