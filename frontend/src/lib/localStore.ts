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

let activeStorage: Storage | undefined;
let filtersCache: StoredFilters | null | undefined;
let hostTagsCache: HostTags | undefined;
let catalogCache: string[] | undefined;

function ensureStorageCurrent() {
  if (activeStorage === window.localStorage) return;
  activeStorage = window.localStorage;
  filtersCache = undefined;
  hostTagsCache = undefined;
  catalogCache = undefined;
}

function warnStorage(message: string, error: unknown) {
  console.warn(`[localStore] ${message}`, error);
}

function readJSON<T>(key: string, fallback: T): T {
  ensureStorageCurrent();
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
  ensureStorageCurrent();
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

function writeLocalStorage(key: string, value: unknown) {
  window.localStorage.setItem(key, JSON.stringify(value));
}

export function loadFilters(): StoredFilters | null {
  ensureStorageCurrent();
  if (filtersCache === undefined) {
    filtersCache = readJSON<StoredFilters | null>(K_FILTERS, null);
  }
  return filtersCache;
}

export function getFiltersSnapshot(): StoredFilters | null {
  return loadFilters();
}

export function saveFilters(filters: StoredFilters) {
  filtersCache = filters;
  writeJSON(K_FILTERS, filters);
}

export function loadHostTags(): HostTags {
  ensureStorageCurrent();
  if (hostTagsCache === undefined) {
    hostTagsCache = readJSON<HostTags>(K_HOST_TAGS, {});
  }
  return hostTagsCache;
}

export function getHostTagsSnapshot(): HostTags {
  return loadHostTags();
}

export function setHostTags(hostId: number, tags: string[]) {
  const hostTags = { ...loadHostTags() };
  const normalized = normalizeTags(tags);
  if (normalized.length > 0) {
    hostTags[hostId] = normalized;
  } else {
    delete hostTags[hostId];
  }
  hostTagsCache = hostTags;
  writeJSON(K_HOST_TAGS, hostTags);
}

export function loadTagCatalog(): string[] {
  ensureStorageCurrent();
  if (catalogCache === undefined) {
    catalogCache = readJSON<string[]>(K_CATALOG, []);
  }
  return catalogCache;
}

export function getTagCatalogSnapshot(): string[] {
  return loadTagCatalog();
}

export function saveTagCatalog(tags: string[]) {
  catalogCache = sortTags(normalizeTags(tags));
  writeJSON(K_CATALOG, catalogCache);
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

  const catalog = loadTagCatalog();
  const nextCatalog = catalog.filter((item) => item !== tag);
  const catalogChanged = nextCatalog.length !== catalog.length;

  const hostTags = loadHostTags();
  const nextHostTags: HostTags = {};
  let hostTagsChanged = false;
  for (const [hostId, tags] of Object.entries(hostTags)) {
    const nextTags = tags.filter((item) => item !== tag);
    if (nextTags.length !== tags.length) {
      hostTagsChanged = true;
    }
    if (nextTags.length > 0) {
      nextHostTags[Number(hostId)] = nextTags;
    }
  }

  const filters = loadFilters();
  const nextFilters = filters
    ? { ...filters, localTags: filters.localTags.filter((item) => item !== tag) }
    : null;
  const filtersChanged = Boolean(
    filters && nextFilters.localTags.length !== filters.localTags.length,
  );

  if (!catalogChanged && !hostTagsChanged && !filtersChanged) return;

  catalogCache = nextCatalog;
  hostTagsCache = nextHostTags;
  filtersCache = nextFilters;
  try {
    writeLocalStorage(K_CATALOG, nextCatalog);
    writeLocalStorage(K_HOST_TAGS, nextHostTags);
    if (nextFilters) {
      writeLocalStorage(K_FILTERS, nextFilters);
    }
  } catch (error) {
    warnStorage(`failed to remove tag ${tag}`, error);
  }
  dispatchStoreChanged();
}

export function subscribe(cb: () => void) {
  window.addEventListener(STORE_CHANGED_EVENT, cb);
  return () => window.removeEventListener(STORE_CHANGED_EVENT, cb);
}
