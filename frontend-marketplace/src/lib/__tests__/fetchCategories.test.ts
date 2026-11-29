import { fetchCategories, peekCategories } from "@/lib/fetchCategories";
import { clearJsonCacheForTests } from "@/lib/jsonCache";

const rows = [
  { id: 1, name: "Soups", products_count: 5 },
  { id: 2, name: "Salads", products_count: 13 },
];

function mockFetch(body: unknown, status = 200) {
  const fn = jest.fn(async () => ({ ok: status === 200, status, json: async () => body })) as unknown as jest.Mock;
  global.fetch = fn as unknown as typeof fetch;
  return fn;
}

beforeEach(() => clearJsonCacheForTests());

describe("fetchCategories", () => {
  it("returns the shelves and remembers them for the next visit to the shop", async () => {
    const fetchMock = mockFetch(rows);
    expect(peekCategories()).toBeUndefined();
    expect(await fetchCategories()).toEqual(rows);
    expect(peekCategories()).toEqual(rows);
    await fetchCategories();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("accepts the paginated shape", async () => {
    mockFetch({ results: rows, count: 2 });
    expect(await fetchCategories()).toEqual(rows);
  });

  it("shares one request between simultaneous callers", async () => {
    const fetchMock = mockFetch(rows);
    await Promise.all([fetchCategories(), fetchCategories()]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("rejects on a server error and caches nothing", async () => {
    mockFetch({}, 500);
    await expect(fetchCategories()).rejects.toThrow();
    expect(peekCategories()).toBeUndefined();
  });
});
