/**
 * Tiny in-memory cache for public catalogue GETs (listing pages, categories, product
 * cards).
 *
 * Why it exists: the shop and product page used to refetch the same JSON every time a
 * filter or a filling was toggled back and forth, and blanked the screen while doing so.
 * With this cache, a response seen in the last minute is available synchronously (so the
 * UI can swap content in the same frame), identical in-flight requests are shared, and a
 * response keeps arriving even when the caller that asked for it has moved on (so going
 * back to the previous filter is instant).
 *
 * Only for data that is identical for every visitor. Values are shared by reference:
 * callers must treat them as read-only.
 *
 * Every address is stored with the page's language (``?lang=ru``, see ``withLang``): the
 * same product in Russian and in English are two entries, and the API is asked for the
 * language the page is in.
 */

import { withLang } from "@/i18n/siteLanguage";

export const JSON_CACHE_FRESH_MS = 60_000;
const MAX_ENTRIES = 160;

interface Entry {
  data: unknown;
  at: number;
}

const store = new Map<string, Entry>();
const inflight = new Map<string, Promise<unknown>>();

export class HttpStatusError extends Error {
  readonly status: number;

  constructor(status: number, url: string) {
    super(`Request failed (${status}): ${url}`);
    this.name = "HttpStatusError";
    this.status = status;
  }
}

function remember(url: string, data: unknown): void {
  // Map keeps insertion order: re-inserting moves the key to the "newest" end.
  store.delete(url);
  store.set(url, { data, at: Date.now() });
  while (store.size > MAX_ENTRIES) {
    const oldest = store.keys().next().value;
    if (oldest === undefined) break;
    store.delete(oldest);
  }
}

/** The cached value if it is younger than ``maxAgeMs``, else ``undefined``. */
export function peekJson<T>(
  url: string,
  maxAgeMs: number = JSON_CACHE_FRESH_MS
): T | undefined {
  const entry = store.get(withLang(url));
  if (!entry) return undefined;
  if (Date.now() - entry.at > maxAgeMs) return undefined;
  return entry.data as T;
}

/** Age in ms of the cached value, or ``undefined`` when nothing is cached. */
export function jsonAge(url: string): number | undefined {
  const entry = store.get(withLang(url));
  return entry ? Date.now() - entry.at : undefined;
}

/** Put a value the caller already has (e.g. server-rendered) into the cache. */
export function seedJson(url: string, data: unknown): void {
  remember(withLang(url), data);
}

function abortError(): DOMException {
  return new DOMException("The operation was aborted.", "AbortError");
}

function raceWithSignal<T>(promise: Promise<T>, signal?: AbortSignal): Promise<T> {
  if (!signal) return promise;
  if (signal.aborted) return Promise.reject(abortError());
  return new Promise<T>((resolve, reject) => {
    const onAbort = () => reject(abortError());
    signal.addEventListener("abort", onAbort, { once: true });
    promise.then(
      (value) => {
        signal.removeEventListener("abort", onAbort);
        resolve(value);
      },
      (err) => {
        signal.removeEventListener("abort", onAbort);
        reject(err);
      }
    );
  });
}

export interface FetchJsonOptions {
  signal?: AbortSignal;
  /** Reuse a cached value younger than this (default one minute). */
  maxAgeMs?: number;
  /** Skip the cache and go to the network (the result still refreshes the cache). */
  force?: boolean;
}

/**
 * GET ``url`` as JSON through the cache. Concurrent calls for one URL share a single
 * request. The request is not cancelled when ``signal`` aborts — only the caller stops
 * waiting — so its result still lands in the cache.
 */
export function fetchJsonCached<T>(
  requestedUrl: string,
  { signal, maxAgeMs = JSON_CACHE_FRESH_MS, force = false }: FetchJsonOptions = {}
): Promise<T> {
  const url = withLang(requestedUrl);
  if (!force) {
    const hit = peekJson<T>(url, maxAgeMs);
    if (hit !== undefined) {
      return signal?.aborted ? Promise.reject(abortError()) : Promise.resolve(hit);
    }
  }

  let pending = inflight.get(url) as Promise<T> | undefined;
  if (!pending) {
    pending = (async () => {
      try {
        const res = await fetch(url, { headers: { Accept: "application/json" } });
        if (!res.ok) throw new HttpStatusError(res.status, url);
        const data = (await res.json()) as T;
        remember(url, data);
        return data;
      } finally {
        inflight.delete(url);
      }
    })();
    inflight.set(url, pending);
  }
  return raceWithSignal(pending, signal);
}

/** Warm the cache for ``url`` without caring about the result. */
export function prefetchJson(url: string, maxAgeMs: number = JSON_CACHE_FRESH_MS): void {
  if (peekJson(url, maxAgeMs) !== undefined || inflight.has(withLang(url))) return;
  fetchJsonCached(url, { maxAgeMs }).catch(() => {
    /* a failed prefetch is simply a cache miss later */
  });
}

/** Run ``task`` when the browser is idle (soon, if it has no idle callback). */
export function whenIdle(task: () => void, timeoutMs = 1500): () => void {
  if (typeof window === "undefined") return () => {};
  const w = window as Window & {
    requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => number;
    cancelIdleCallback?: (handle: number) => void;
  };
  if (typeof w.requestIdleCallback === "function") {
    const handle = w.requestIdleCallback(task, { timeout: timeoutMs });
    return () => w.cancelIdleCallback?.(handle);
  }
  const handle = window.setTimeout(task, 400);
  return () => window.clearTimeout(handle);
}

/** True when the visitor asked the browser to save data: skip speculative requests. */
export function shouldSkipPrefetch(): boolean {
  if (typeof navigator === "undefined") return true;
  const connection = (navigator as Navigator & { connection?: { saveData?: boolean } })
    .connection;
  return Boolean(connection?.saveData);
}

/** Drop cached entries whose URL starts with ``prefix`` (all entries when omitted). */
export function invalidateJson(prefix?: string): void {
  if (prefix === undefined) {
    store.clear();
    return;
  }
  for (const key of [...store.keys()]) {
    if (key.startsWith(prefix)) store.delete(key);
  }
}

/** @internal Test helper */
export function clearJsonCacheForTests(): void {
  store.clear();
  inflight.clear();
}
