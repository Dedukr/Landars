import {
  clearJsonCacheForTests,
  fetchJsonCached,
  HttpStatusError,
  invalidateJson,
  jsonAge,
  peekJson,
  prefetchJson,
  seedJson,
  JSON_CACHE_FRESH_MS,
} from "@/lib/jsonCache";

function mockFetch(handler: (url: string) => { status?: number; body?: unknown }) {
  const fn = jest.fn(async (url: string) => {
    const { status = 200, body = {} } = handler(url);
    return { ok: status >= 200 && status < 300, status, json: async () => body } as Response;
  });
  global.fetch = fn as unknown as typeof fetch;
  return fn;
}

beforeEach(() => {
  clearJsonCacheForTests();
  jest.useRealTimers();
});

describe("fetchJsonCached", () => {
  it("shares one request between concurrent callers", async () => {
    const fetchMock = mockFetch(() => ({ body: { a: 1 } }));
    const [x, y] = await Promise.all([
      fetchJsonCached("/api/x/"),
      fetchJsonCached("/api/x/"),
    ]);
    expect(x).toEqual({ a: 1 });
    expect(y).toBe(x);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("serves a fresh value without a request and exposes it synchronously", async () => {
    const fetchMock = mockFetch(() => ({ body: { n: 1 } }));
    await fetchJsonCached("/api/x/");
    expect(peekJson("/api/x/")).toEqual({ n: 1 });
    await fetchJsonCached("/api/x/");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("goes back to the network once the value is older than maxAgeMs", async () => {
    jest.useFakeTimers();
    const fetchMock = mockFetch(() => ({ body: { n: 1 } }));
    await fetchJsonCached("/api/x/");
    jest.advanceTimersByTime(JSON_CACHE_FRESH_MS + 1);
    expect(peekJson("/api/x/")).toBeUndefined();
    expect(jsonAge("/api/x/")).toBeGreaterThan(JSON_CACHE_FRESH_MS);
    await fetchJsonCached("/api/x/");
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("force skips a fresh value and refreshes the cache", async () => {
    let n = 0;
    const fetchMock = mockFetch(() => ({ body: { n: ++n } }));
    await fetchJsonCached("/api/x/");
    const second = await fetchJsonCached<{ n: number }>("/api/x/", { force: true });
    expect(second.n).toBe(2);
    expect(peekJson<{ n: number }>("/api/x/")?.n).toBe(2);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("rejects with the status on an error response and caches nothing", async () => {
    mockFetch(() => ({ status: 404 }));
    await expect(fetchJsonCached("/api/missing/")).rejects.toMatchObject({
      name: "HttpStatusError",
      status: 404,
    });
    await expect(fetchJsonCached("/api/missing/")).rejects.toBeInstanceOf(HttpStatusError);
    expect(peekJson("/api/missing/")).toBeUndefined();
  });

  it("an aborted caller stops waiting but the response still lands in the cache", async () => {
    let release: (() => void) | undefined;
    global.fetch = jest.fn(
      () =>
        new Promise<Response>((resolve) => {
          release = () =>
            resolve({ ok: true, status: 200, json: async () => ({ late: true }) } as Response);
        })
    ) as unknown as typeof fetch;

    const controller = new AbortController();
    const waiting = fetchJsonCached("/api/slow/", { signal: controller.signal });
    controller.abort();
    await expect(waiting).rejects.toMatchObject({ name: "AbortError" });

    release?.();
    await new Promise((r) => setTimeout(r, 0));
    expect(peekJson("/api/slow/")).toEqual({ late: true });
  });

  it("rejects immediately for a signal that is already aborted", async () => {
    mockFetch(() => ({}));
    seedJson("/api/x/", { n: 1 });
    const controller = new AbortController();
    controller.abort();
    await expect(
      fetchJsonCached("/api/x/", { signal: controller.signal })
    ).rejects.toMatchObject({ name: "AbortError" });
  });
});

describe("cache bookkeeping", () => {
  it("seedJson makes a value available without any request", () => {
    const fetchMock = mockFetch(() => ({}));
    seedJson("/api/seeded/", { s: 1 });
    expect(peekJson("/api/seeded/")).toEqual({ s: 1 });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("invalidateJson drops entries by prefix, or everything", () => {
    seedJson("/api/products/1/", 1);
    seedJson("/api/products/2/", 2);
    seedJson("/api/categories/", 3);
    invalidateJson("/api/products/");
    expect(peekJson("/api/products/1/")).toBeUndefined();
    expect(peekJson("/api/categories/")).toBe(3);
    invalidateJson();
    expect(peekJson("/api/categories/")).toBeUndefined();
  });

  it("keeps the number of entries bounded, dropping the oldest", () => {
    for (let i = 0; i < 200; i++) seedJson(`/api/n/${i}/`, i);
    expect(peekJson("/api/n/0/")).toBeUndefined();
    expect(peekJson("/api/n/199/")).toBe(199);
  });

  it("prefetchJson warms the cache and never throws", async () => {
    const fetchMock = mockFetch((url) => (url.includes("bad") ? { status: 500 } : { body: { ok: 1 } }));
    prefetchJson("/api/good/");
    prefetchJson("/api/good/");
    prefetchJson("/api/bad/");
    await new Promise((r) => setTimeout(r, 0));
    expect(peekJson("/api/good/")).toEqual({ ok: 1 });
    expect(peekJson("/api/bad/")).toBeUndefined();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
