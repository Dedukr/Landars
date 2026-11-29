import React from "react";
import { act, render, screen, waitFor } from "@testing-library/react";
import ProductGrid from "@/components/ProductGrid";
import { clearJsonCacheForTests } from "@/lib/jsonCache";
import { EMPTY_SHOP_FILTERS, type ShopListingFilters } from "@/types/shop-filters";
import type { ApiCategoryGroup } from "@/lib/prepareHomeDisplayCategories";

jest.mock("@/contexts/AuthContext", () => ({ useAuth: () => ({ user: null }) }));
jest.mock("@/contexts/CartContext", () => ({
  useCart: () => ({ cart: [], addToCart: jest.fn(), removeFromCart: jest.fn() }),
}));
jest.mock("@/contexts/WishlistContext", () => ({
  useWishlist: () => ({ wishlist: [], addToWishlist: jest.fn(), removeFromWishlist: jest.fn() }),
}));
jest.mock("@/components/SignInPopup", () => ({ __esModule: true, default: () => null }));
jest.mock("@/components/shop/ShopProductTile", () => ({
  __esModule: true,
  default: ({ product }: { product: { id: number; name: string } }) => (
    <article data-testid="tile" data-product-id={product.id}>
      {product.name}
    </article>
  ),
}));
jest.mock("@/lib/jsonCache", () => ({
  ...jest.requireActual("@/lib/jsonCache"),
  // No background prefetch: the tests count requests exactly.
  shouldSkipPrefetch: () => true,
}));

const product = (id: number) => ({ id, name: `Dish ${id}`, price: "5.00" });

/** Responses keyed by the `categories` query value ("" = no category filter). */
function mockApi(pages: Record<string, number[]>, delayMs = 0) {
  const calls: string[] = [];
  global.fetch = jest.fn(async (url: string) => {
    calls.push(url);
    const categories = new URL(url, "http://localhost").searchParams.get("categories") ?? "";
    const ids = pages[categories] ?? [];
    if (delayMs) await new Promise((r) => setTimeout(r, delayMs));
    return {
      ok: true,
      status: 200,
      json: async () => ({ results: ids.map(product), count: ids.length }),
    } as Response;
  }) as unknown as typeof fetch;
  return calls;
}

const withCategories = (categories: number[]): ShopListingFilters => ({
  ...EMPTY_SHOP_FILTERS,
  categories,
});

const tileIds = () => screen.queryAllByTestId("tile").map((el) => el.getAttribute("data-product-id"));

beforeEach(() => {
  clearJsonCacheForTests();
});

describe("ProductGrid", () => {
  it("shows skeletons only for the very first load", async () => {
    mockApi({ "": [1, 2, 3] }, 20);
    const { container } = render(<ProductGrid filters={EMPTY_SHOP_FILTERS} />);
    expect(container.querySelectorAll(".animate-pulse").length).toBeGreaterThan(0);
    await waitFor(() => expect(tileIds()).toEqual(["1", "2", "3"]));
    expect(container.querySelectorAll(".animate-pulse").length).toBe(0);
  });

  it("keeps the current cards on screen (dimmed) while a changed filter loads, then swaps only what differs", async () => {
    const calls = mockApi({ "": [1, 2, 3, 4], "10": [2, 3, 9] }, 40);
    const { container, rerender } = render(<ProductGrid filters={EMPTY_SHOP_FILTERS} />);
    await waitFor(() => expect(tileIds()).toEqual(["1", "2", "3", "4"]));
    const kept = screen.getAllByTestId("tile")[1]; // dish 2, present in both lists

    rerender(<ProductGrid filters={withCategories([10])} />);

    // Mid-flight: nothing was blanked, no skeleton, the grid is dimmed and says so.
    expect(tileIds()).toEqual(["1", "2", "3", "4"]);
    expect(container.querySelectorAll(".animate-pulse").length).toBe(0);
    expect(container.querySelector(".grid")?.className).toContain("opacity-50");
    expect(screen.getByRole("status")).toHaveTextContent("Updating…");
    expect(container.querySelector("section")).toHaveAttribute("aria-busy", "true");

    await waitFor(() => expect(tileIds()).toEqual(["2", "3", "9"]));
    // The card that is in both lists is the same DOM node: it was not re-created.
    expect(screen.getAllByTestId("tile")[0]).toBe(kept);
    expect(container.querySelector(".grid")?.className).toContain("opacity-100");
    expect(calls).toHaveLength(2);
  });

  it("swaps to a listing it has already shown in the same render, with no request", async () => {
    const calls = mockApi({ "": [1, 2], "10": [3, 4] });
    const { rerender, container } = render(<ProductGrid filters={EMPTY_SHOP_FILTERS} />);
    await waitFor(() => expect(tileIds()).toEqual(["1", "2"]));
    rerender(<ProductGrid filters={withCategories([10])} />);
    await waitFor(() => expect(tileIds()).toEqual(["3", "4"]));
    const before = calls.length;

    rerender(<ProductGrid filters={EMPTY_SHOP_FILTERS} />);
    await act(async () => {});
    expect(tileIds()).toEqual(["1", "2"]);
    expect(container.querySelector(".grid")?.className).toContain("opacity-100");
    expect(calls).toHaveLength(before);
  });

  it("does not refetch when only the identity of the filters changes", async () => {
    const calls = mockApi({ "": [1, 2] });
    const { rerender } = render(<ProductGrid filters={{ ...EMPTY_SHOP_FILTERS }} />);
    await waitFor(() => expect(tileIds()).toEqual(["1", "2"]));
    rerender(<ProductGrid filters={{ ...EMPTY_SHOP_FILTERS }} />);
    rerender(<ProductGrid filters={{ ...EMPTY_SHOP_FILTERS }} categoryGroups={[]} />);
    await act(async () => {});
    expect(calls).toHaveLength(1);
  });

  it("does not refetch when the category groups arrive and resolve to the same request", async () => {
    const calls = mockApi({ "5,6": [7, 8] });
    // A ?category_group= link already resolved to ids 5,6 before the groups loaded.
    const filters = withCategories([5, 6]);
    const groups: ApiCategoryGroup[] = [
      { id: 3, name: "Group", category_ids: [5, 6], category_names: ["A", "B"] },
    ];
    const { rerender } = render(<ProductGrid filters={filters} categoryGroups={[]} />);
    await waitFor(() => expect(tileIds()).toEqual(["7", "8"]));
    rerender(<ProductGrid filters={filters} categoryGroups={groups} />);
    await act(async () => {});
    expect(calls).toHaveLength(1);
  });

  it("an older, slower response never overwrites a newer filter's cards", async () => {
    global.fetch = jest.fn(async (url: string) => {
      const categories = new URL(url, "http://localhost").searchParams.get("categories") ?? "";
      await new Promise((r) => setTimeout(r, categories === "10" ? 80 : 5));
      const ids = categories === "10" ? [10] : [20];
      return {
        ok: true,
        status: 200,
        json: async () => ({ results: ids.map(product), count: ids.length }),
      } as Response;
    }) as unknown as typeof fetch;

    const { rerender } = render(<ProductGrid filters={withCategories([10])} />);
    rerender(<ProductGrid filters={withCategories([20])} />);
    await waitFor(() => expect(tileIds()).toEqual(["20"]));
    await new Promise((r) => setTimeout(r, 120));
    expect(tileIds()).toEqual(["20"]);
  });

  it("shows the error state and recovers on retry", async () => {
    let fail = true;
    global.fetch = jest.fn(async () => {
      if (fail) return { ok: false, status: 500, json: async () => ({}) } as Response;
      return { ok: true, status: 200, json: async () => ({ results: [product(1)], count: 1 }) } as Response;
    }) as unknown as typeof fetch;
    const spy = jest.spyOn(console, "error").mockImplementation(() => {});

    render(<ProductGrid filters={EMPTY_SHOP_FILTERS} />);
    const retry = await screen.findByRole("button", { name: /try again|retry/i });
    fail = false;
    await act(async () => retry.click());
    await waitFor(() => expect(tileIds()).toEqual(["1"]));
    spy.mockRestore();
  });
});
