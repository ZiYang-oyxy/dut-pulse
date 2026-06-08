import type { SortDir, SortKey, State, Window } from "../types";

export const K_FILTERS = "dut-pulse:filters:v1";
export const K_HOST_TAGS = "dut-pulse:host-tags:v1";
export const K_CATALOG = "dut-pulse:tag-catalog:v1";
export const STORE_CHANGED_EVENT = "dut-pulse:store-changed";

export interface StoredFilters {
  window: Window;
  state: State[];
  category: string[];
  group: string[];
  q?: string;
  sort?: SortKey;
  sortDir?: SortDir;
  localTags: string[];
}

export type HostTags = Record<number, string[]>;

function warnStorage(message: string, error: unknown) {
  console.warn(`[localStore] ${message}`, error);
}

function readJSON<T>(key: string, fallback: T): T {
  try {
    const raw = window.localStorage.getItem(key);
    if (raw == null) return fallback;
    return JSON.parse(raw) as T;
  } catch (error) {
    warnStorage(`failed to read ${key}`, error);
    return fallback;
  }
}

function dispatchStoreChanged() {
  window.dispatchEvent(new Event(STORE_CHANGED_EVENT));
}

function writeJSON(key: string, value: unknown) {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch (error) {
    warnStorage(`failed to write ${key}`, error);
  }
  dispatchStoreChanged();
}

function normalizeTags(tags: string[]) {
  return [...new Set(tags.map((tag) => tag.trim()).filter(Boolean))];
}

function sortTags(tags: string[]) {
  return [...tags].sort((a, b) => a.localeCompare(b, "zh-u-co-stroke"));
}

export function loadFilters(): StoredFilters | null {
  return readJSON<StoredFilters | null>(K_FILTERS, null);
}

export function getFiltersSnapshot(): StoredFilters | null {
  return loadFilters();
}

export function saveFilters(filters: StoredFilters) {
  writeJSON(K_FILTERS, filters);
}

export function loadHostTags(): HostTags {
  return readJSON<HostTags>(K_HOST_TAGS, {});
}

export function getHostTagsSnapshot(): HostTags {
  return loadHostTags();
}

export function setHostTags(hostId: number, tags: string[]) {
  const hostTags = loadHostTags();
  const normalized = normalizeTags(tags);
  if (normalized.length > 0) {
    hostTags[hostId] = normalized;
  } else {
    delete hostTags[hostId];
  }
  writeJSON(K_HOST_TAGS, hostTags);
}

export function loadTagCatalog(): string[] {
  return readJSON<string[]>(K_CATALOG, []);
}

export function getTagCatalogSnapshot(): string[] {
  return loadTagCatalog();
}

export function saveTagCatalog(tags: string[]) {
  writeJSON(K_CATALOG, sortTags(normalizeTags(tags)));
}

export function addTag(name: string) {
  const tag = name.trim();
  if (!tag) return;
  const catalog = loadTagCatalog();
  if (catalog.includes(tag)) return;
  saveTagCatalog([...catalog, tag]);
}

export function removeTag(name: string) {
  const tag = name.trim();
  if (!tag) return;

  saveTagCatalog(loadTagCatalog().filter((item) => item !== tag));

  const hostTags = loadHostTags();
  for (const [hostId, tags] of Object.entries(hostTags)) {
    const nextTags = tags.filter((item) => item !== tag);
    if (nextTags.length > 0) {
      hostTags[Number(hostId)] = nextTags;
    } else {
      delete hostTags[Number(hostId)];
    }
  }
  writeJSON(K_HOST_TAGS, hostTags);

  const filters = loadFilters();
  if (filters) {
    saveFilters({
      ...filters,
      localTags: filters.localTags.filter((item) => item !== tag),
    });
  }
}

export function subscribe(cb: () => void) {
  window.addEventListener(STORE_CHANGED_EVENT, cb);
  return () => window.removeEventListener(STORE_CHANGED_EVENT, cb);
}
