import type { ProductDetail, ProductOption } from "@/components/product/types";
import { clearJsonCacheForTests, peekJson } from "@/lib/jsonCache";
import {
  optimisticVersion,
  prefetchSiblingDetails,
  productDetailUrl,
  productIdFromPath,
  productIdForRef,
  productRefFromPath,
  replaceProductUrl,
  seedProductDetail,
  peekProductDetail,
} from "@/lib/productDetailClient";

const beef: ProductOption = {
  id: 1,
  name: "Dumplings with Beef",
  filling: "Beef",
  size: "",
  storage: "frozen",
  storage_label: "Frozen",
  price: "12.00",
  description: "Beef dumplings",
  primary_image: "https://cdn.test/1.jpg",
  promo_group: "",
  ships_by_post: true,
};
const lamb: ProductOption = {
  ...beef,
  id: 2,
  name: "Dumplings with Lamb",
  filling: "Lamb",
  price: "13.50",
  description: "Lamb dumplings…",
  primary_image: "https://cdn.test/2.jpg",
};

const base: ProductDetail = {
  id: 1,
  name: beef.name,
  description: "A very long beef description",
  price: "12.00",
  images: ["https://cdn.test/1.jpg", "https://cdn.test/1b.jpg"],
  primary_image: "https://cdn.test/1.jpg",
  categories: ["Dumplings"],
  storage: "frozen",
  storage_label: "Frozen",
  promo_group: "",
  promo: null,
  family: { id: 9, name: "Pelmeni", filling_label: "Filling", size_label: "Size" },
  options: [beef, lamb],
};

beforeEach(() => clearJsonCacheForTests());

describe("optimisticVersion", () => {
  it("takes the version's own name, price, storage, photo and text from its option row", () => {
    const shown = optimisticVersion(base, lamb);
    expect(shown).toMatchObject({
      id: 2,
      name: "Dumplings with Lamb",
      price: "13.50",
      description: "Lamb dumplings…",
      filling: "Lamb",
      storage: "frozen",
      primary_image: "https://cdn.test/2.jpg",
      images: ["https://cdn.test/2.jpg"],
    });
  });

  it("keeps what belongs to the whole card", () => {
    const shown = optimisticVersion(base, lamb);
    expect(shown.family).toBe(base.family);
    expect(shown.options).toBe(base.options);
    expect(shown.categories).toEqual(["Dumplings"]);
  });

  it("keeps the promotion only when the version has the same promo group", () => {
    const promo = { group: "jerky_5_1", badge: "5 + 1 FREE" };
    const promoBase = { ...base, promo_group: "jerky_5_1", promo };
    expect(optimisticVersion(promoBase, { ...lamb, promo_group: "jerky_5_1" }).promo).toBe(promo);
    expect(optimisticVersion(promoBase, { ...lamb, promo_group: "" }).promo).toBeNull();
  });

  it("has no photo list when the option has none", () => {
    const shown = optimisticVersion(base, { ...lamb, primary_image: null });
    expect(shown.images).toEqual([]);
    expect(shown.primary_image).toBeNull();
  });
});

describe("productIdFromPath", () => {
  it.each([
    ["/product/123/", 123],
    ["/product/123", 123],
    ["/product/abc/", null],
    ["/shop/", null],
    ["/product/12/reviews/", null],
    [null, null],
    [undefined, null],
  ])("%s -> %s", (path, expected) => {
    expect(productIdFromPath(path as string | null | undefined)).toBe(expected);
  });
});

describe("replaceProductUrl", () => {
  it("rewrites the address without navigating", () => {
    const spy = jest.spyOn(window.history, "replaceState");
    replaceProductUrl(77);
    expect(spy).toHaveBeenCalledWith(null, "", "/product/77/");
    expect(window.location.pathname).toBe("/product/77/");
    spy.mockClear();
    replaceProductUrl(77);
    expect(spy).not.toHaveBeenCalled();
    spy.mockRestore();
  });
});

describe("seeding and prefetching", () => {
  it("a seeded product is available synchronously", () => {
    seedProductDetail(base);
    expect(peekProductDetail(1)).toBe(base);
    expect(peekJson(productDetailUrl(1))).toBe(base);
  });

  it("warms every other version once the browser is idle", async () => {
    const fetchMock = jest.fn(async (url: string) => ({
      ok: true,
      status: 200,
      json: async () => ({ id: Number(/(\d+)\/$/.exec(url)?.[1]) }),
    })) as unknown as typeof fetch;
    global.fetch = fetchMock;
    jest.useFakeTimers();
    const cancel = prefetchSiblingDetails(base);
    jest.advanceTimersByTime(2000);
    jest.useRealTimers();
    await new Promise((r) => setTimeout(r, 0));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect((fetchMock as jest.Mock).mock.calls[0][0]).toBe("/api/products/2/");
    cancel();
  });

  it("does nothing for a card with a single version", () => {
    const fetchMock = jest.fn();
    global.fetch = fetchMock as unknown as typeof fetch;
    prefetchSiblingDetails({ ...base, options: [] });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("productRefFromPath / productIdForRef", () => {
  it("reads a slug or id from the address", () => {
    expect(productRefFromPath("/product/beef-pelmeni/")).toBe("beef-pelmeni");
    expect(productRefFromPath("/product/12")).toBe("12");
    expect(productRefFromPath("/product/a/reviews/")).toBeNull();
    expect(productRefFromPath("/shop/")).toBeNull();
  });

  it("finds the version a slug points at", () => {
    const product = {
      id: 1,
      slug: "pelmeni-beef",
      options: [{ id: 1, slug: "pelmeni-beef" }, { id: 2, slug: "pelmeni-lamb" }],
    } as unknown as ProductDetail;
    expect(productIdForRef("pelmeni-lamb", product)).toBe(2);
    expect(productIdForRef("pelmeni-beef", product)).toBe(1);
    expect(productIdForRef("nope", product)).toBeNull();
    expect(productIdForRef("42", null)).toBe(42);
    expect(productIdForRef("pelmeni-beef", null)).toBeNull();
  });

  it("rewrites the address to a slug", () => {
    replaceProductUrl("pelmeni-lamb");
    expect(window.location.pathname).toBe("/product/pelmeni-lamb/");
  });
});
