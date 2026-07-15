export type State = "BUSY" | "OCCUPIED" | "IDLE_R" | "FREE" | "UNREACH" | "AUTHFAIL";
export type Window = "24h" | "7d" | "30d";

export interface OverlayEntry {
  start_ts: number;
  end_ts: number;
  label: string;
  detail: string;
}

export interface HostOverlay {
  marker: boolean;
  marker_label?: string | null;
  marker_tooltip?: string | null;
  entries?: OverlayEntry[];
}

// 单桶代表色:
// - "NONE" / 单状态字符串:桶内只观察到一种状态(或无样本),后端直接返字符串
// - 对象形态:桶内多状态共存,dom 是按 PRIORITY 选出的代表色,dist 是 state→count
export type HeatmapBucket =
  | "NONE"
  | State
  | { dom: State; dist: Partial<Record<State, number>> };

export interface SummaryCounts {
  BUSY: number;
  OCCUPIED: number;
  IDLE_R: number;
  FREE: number;
  UNREACH: number;
  AUTHFAIL: number;
  STALE: number;
}

export interface SummaryResponse {
  last_sample_ts: number | null;
  counts: SummaryCounts;
  total: number;
}

export interface HostCurrent {
  load_ratio: number | null;
  load_5m: number | null;
  nproc: number | null;
  active_users: number | null;
  min_idle_sec: number | null;
  top_user: string | null;
  top_user_from: string | null;
  disk_root_pct: number | null;
  cpu_busy_pct: number | null;
  mem_used_pct: number | null;
  last_login_ts: number | null;
}

export interface HostListItem {
  id: number;
  hostname: string;
  ssh_target: string;
  jump_target?: string | null;
  category: string | null;
  group: string | null;
  tags: string[];
  state: State;
  stale: boolean;
  current: HostCurrent;
  heatmap: HeatmapBucket[];
  vacancy_rate: number | null;
  login_heatmap: number[];
  reboot_heatmap?: number[];
  overlay?: HostOverlay;
}

export interface HostListResponse {
  hosts: HostListItem[];
  total: number;
  limit?: number;
  offset?: number;
}

export interface HostInfo {
  id: number;
  hostname: string;
  ssh_target: string;
  jump_target?: string | null;
  category: string | null;
  group: string | null;
  tags: string[];
  enabled: boolean;
  notes: string | null;
  state: State;
  stale: boolean;
}

export interface HostKpi {
  load_ratio: number | null;
  load_5m: number | null;
  nproc: number | null;
  active_users: number | null;
  min_idle_sec: number | null;
  disk_root_pct: number | null;
  disk_root_free_gb: number | null;
  cpu_busy_pct: number | null;
  mem_used_pct: number | null;
  users_7d: number;
  logins_7d: number;
}

export interface TimelineSegment {
  ts: number;
  state: State;
  duration_sec: number;
}

export interface SessionItem {
  user: string;
  from_ip: string | null;
  login_ts: number;
  logout_ts: number | null;
  duration_sec: number;
  alive: boolean;
}

export interface TimelineBucketDetail {
  user: string;
  login_ts: number;
  from_ip: string | null;
}

export interface TimelineBuckets {
  count: number;
  bucket_sec: number;
  start_ts: number;
  login: number[];
  reboot: number[];
  login_detail: TimelineBucketDetail[][];
  login_overflow: number[];
}

export interface HostDetail {
  host: HostInfo;
  kpi: HostKpi;
  reasons?: string[];
  timeline: TimelineSegment[];
  sessions: SessionItem[];
  buckets?: TimelineBuckets;
  overlay?: HostOverlay;
}

export interface Settings {
  load_busy_min: number;
  active_idle_min: number;
  stale_days: number;
  sample_interval_sec: number;
  ssh_timeout_sec: number;
  ssh_concurrency: number;
  retention_days: number;
  raw_excerpt_keep_hours: number;
  webhook_url: string | null;
  [k: string]: unknown;
}

export interface SampleNowResponse {
  ok: boolean;
  state: State;
  ts: number;
  error: string | null;
}

export interface FacetsResponse {
  categories: string[];
  groups: string[];
  tags: string[];
}

export interface ListHostsParams {
  category?: string[];
  group?: string[];
  tag?: string[];
  state?: State[];
  q?: string;
  window?: Window;
  sort?: SortKey;
  sortDir?: SortDir;
  limit?: number;
  offset?: number;
}

export type SortKey =
  | "hostname"
  | "state"
  | "min_idle_sec"
  | "vacancy_rate";
export type SortDir = "asc" | "desc";

// ---- Insights ----

export interface InsightsSummary {
  host_count: number;
  busy_pct: number | null;
  occupancy_pct: number | null;
  waste_pct: number | null;
  online_pct: number | null;
}

export interface InsightsRow {
  host_id: number;
  hostname: string;
  category: string | null;
  group: string | null;
  tags: string[];
  busy_pct: number | null;
  occupancy_pct: number | null;
  waste_pct: number | null;
  online_pct: number | null;
  users_uniq: number;
  reboots: number;
  top_user: string | null;
  top_user_session_sec: number;
}

export interface InsightsTopUser {
  user: string;
  session_sec: number;
  host_count: number;
}

export interface InsightsUtilizationResponse {
  window: Window;
  window_start_ts: number;
  window_end_ts: number;
  summary: InsightsSummary;
  rows: InsightsRow[];
  top_users: InsightsTopUser[];
}

export interface InsightsDailyPoint {
  date: string; // YYYY-MM-DD (本地时区)
  busy_pct: number | null;
  occupancy_pct: number | null;
  waste_pct: number | null;
  online_pct: number | null;
  sample_count: number;
}

export interface InsightsDailyResponse {
  window: Window;
  window_start_ts: number;
  window_end_ts: number;
  tz: string;
  days: InsightsDailyPoint[];
}

export interface InsightsHeatmapCell {
  dow: number; // 1..7 ISO Mon-Sun
  hour: number; // 0..23
  occupancy_pct: number | null;
  sample_count: number;
}

export interface InsightsHeatmapResponse {
  window: Window;
  window_start_ts: number;
  window_end_ts: number;
  tz: string;
  cells: InsightsHeatmapCell[];
}

export interface InsightsReportResponse {
  window: Window;
  generated_ts: number;
  tz: string;
  markdown: string;
}

export interface InsightsParams {
  window?: Window;
  category?: string[];
  group?: string[];
  tag?: string[];
  q?: string;
}

export type InsightsSortKey =
  | "hostname"
  | "busy_pct"
  | "occupancy_pct"
  | "waste_pct"
  | "online_pct"
  | "users_uniq"
  | "reboots";
