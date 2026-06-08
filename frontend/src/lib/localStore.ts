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

const EMPTY_HOST_TAGS: HostTags = {};
const EMPTY_TAG_CATALOG: string[] = [];

let activeStorage: Storage | undefined;
let filtersCache: StoredFilters | null | undefined;
let hostTagsCache: HostTags | undefined;
let catalogCache: string[] | undefined;

function clearCaches() {
  filtersCache = undefined;
  hostTagsCache = undefined;
  catalogCache = undefined;
}

function getStorage(): Storage | null {
  try {
    return window.localStorage;
  } catch (error) {
    activeStorage = undefined;
    clearCaches();
    warnStorage("failed to access localStorage", error);
    return null;
  }
}

function ensureStorageCurrent(storage: Storage) {
  if (activeStorage === storage) return;
  activeStorage = storage;
  clearCaches();
}

function warnStorage(message: string, error: unknown) {
  console.warn(`[localStore] ${message}`, error);
}

function readJSON<T>(storage: Storage, key: string, fallback: T): T {
  try {
    const raw = storage.getItem(key);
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
  const storage = getStorage();
  if (!storage) return false;
  ensureStorageCurrent(storage);
  try {
    storage.setItem(key, JSON.stringify(value));
  } catch (error) {
    warnStorage(`failed to write ${key}`, error);
    return false;
  }
  return true;
}

export const TAG_MAX_LEN = 24;

function clampTag(name: string): string {
  return name.trim().slice(0, TAG_MAX_LEN);
}

function normalizeTags(tags: string[]) {
  return [...new Set(tags.map(clampTag).filter(Boolean))];
}

function sortTags(tags: string[]) {
  return [...tags].sort((a, b) => a.localeCompare(b, "zh-u-co-stroke"));
}

function writeLocalStorage(storage: Storage, key: string, value: unknown) {
  storage.setItem(key, JSON.stringify(value));
}

export function loadFilters(): StoredFilters | null {
  const storage = getStorage();
  if (!storage) return null;
  ensureStorageCurrent(storage);
  if (filtersCache === undefined) {
    filtersCache = readJSON<StoredFilters | null>(storage, K_FILTERS, null);
  }
  return filtersCache;
}

export function getFiltersSnapshot(): StoredFilters | null {
  return loadFilters();
}

export function saveFilters(filters: StoredFilters) {
  if (writeJSON(K_FILTERS, filters)) {
    filtersCache = filters;
    dispatchStoreChanged();
  }
}

export function loadHostTags(): HostTags {
  const storage = getStorage();
  if (!storage) return EMPTY_HOST_TAGS;
  ensureStorageCurrent(storage);
  if (hostTagsCache === undefined) {
    hostTagsCache = readJSON<HostTags>(storage, K_HOST_TAGS, EMPTY_HOST_TAGS);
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
  if (writeJSON(K_HOST_TAGS, hostTags)) {
    hostTagsCache = hostTags;
    dispatchStoreChanged();
  }
}

export function loadTagCatalog(): string[] {
  const storage = getStorage();
  if (!storage) return EMPTY_TAG_CATALOG;
  ensureStorageCurrent(storage);
  if (catalogCache === undefined) {
    catalogCache = readJSON<string[]>(storage, K_CATALOG, EMPTY_TAG_CATALOG);
  }
  return catalogCache;
}

export function getTagCatalogSnapshot(): string[] {
  return loadTagCatalog();
}

export function saveTagCatalog(tags: string[]) {
  const catalog = sortTags(normalizeTags(tags));
  if (writeJSON(K_CATALOG, catalog)) {
    catalogCache = catalog;
    dispatchStoreChanged();
  }
}

export function addTag(name: string) {
  const tag = clampTag(name);
  if (!tag) return;
  const catalog = loadTagCatalog();
  if (catalog.includes(tag)) return;
  saveTagCatalog([...catalog, tag]);
}

export function removeTag(name: string) {
  const tag = clampTag(name);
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
  const nextLocalTags = filters?.localTags.filter((item) => item !== tag) ?? [];
  const filtersChanged = Boolean(filters && nextLocalTags.length !== filters.localTags.length);
  const nextFilters = filters ? { ...filters, localTags: nextLocalTags } : null;

  if (!catalogChanged && !hostTagsChanged && !filtersChanged) return;

  const storage = getStorage();
  if (!storage) return;
  ensureStorageCurrent(storage);

  try {
    writeLocalStorage(storage, K_CATALOG, nextCatalog);
    writeLocalStorage(storage, K_HOST_TAGS, nextHostTags);
    if (nextFilters) {
      writeLocalStorage(storage, K_FILTERS, nextFilters);
    }
  } catch (error) {
    warnStorage(`failed to remove tag ${tag}`, error);
    return;
  }
  catalogCache = nextCatalog;
  hostTagsCache = nextHostTags;
  filtersCache = nextFilters;
  dispatchStoreChanged();
}

const WATCHED_KEYS = new Set([K_FILTERS, K_HOST_TAGS, K_CATALOG]);

export function subscribe(cb: () => void) {
  // 同 tab 内通过自定义事件通知
  window.addEventListener(STORE_CHANGED_EVENT, cb);
  // 跨 tab 通过原生 storage 事件同步（仅监听本应用的三把 key）
  const onStorage = (event: StorageEvent) => {
    if (event.key == null) {
      // localStorage.clear() —— 全量重读
      clearCaches();
      cb();
      return;
    }
    if (!WATCHED_KEYS.has(event.key)) return;
    clearCaches();
    cb();
  };
  window.addEventListener("storage", onStorage);
  return () => {
    window.removeEventListener(STORE_CHANGED_EVENT, cb);
    window.removeEventListener("storage", onStorage);
  };
}
