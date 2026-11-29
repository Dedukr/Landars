import React from "react";
import { act, render, screen, waitFor } from "@testing-library/react";
import ProductRecommendations from "@/components/ProductRecommendations";
import { clearJsonCacheForTests } from "@/lib/jsonCache";

jest.mock("@/contexts/CartContext", () => ({ useCart: () => ({ addToCart: jest.fn() }) }));
jest.mock("@/contexts/WishlistContext", () => ({
  useWishlist: () => ({
    addToWishlist: jest.fn(),
    removeFromWishlist: jest.fn(),
    isInWishlist: () => false,
  }),
}));
jest.mock("@/contexts/AuthContext", () => ({ useAuth: () => ({ user: { id: 1 } }) }));
jest.mock("@/components/SignInPopup", () => ({ __esModule: true, default: () => null }));

const pool = (n: number) =>
  Array.from({ length: n }, (_, i) => ({ id: i + 100, name: `Suggestion ${i + 100}`, price: "5.00" }));

function mockApi(results: unknown[]) {
  const fn = jest.fn(async () => ({
    ok: true,
    status: 200,
    json: async () => ({ results, count: results.length }),
  })) as unknown as jest.Mock;
  global.fetch = fn as unknown as typeof fetch;
  return fn;
}

beforeEach(() => clearJsonCacheForTests());

describe("ProductRecommendations", () => {
  it("makes one small request for the best sellers instead of walking the catalogue", async () => {
    const fetchMock = mockApi(pool(24));
    render(<ProductRecommendations excludeIds={[5, 7]} limit={4} />);
    await waitFor(() => expect(screen.getAllByRole("article")).toHaveLength(4));

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const url = new URL(fetchMock.mock.calls[0][0] as string, "http://localhost");
    expect(url.searchParams.get("limit")).toBe("24");
    expect(url.searchParams.get("sort")).toBe("sales_desc");
    expect(url.searchParams.get("collapse_variants")).toBe("1");
    expect(url.searchParams.get("exclude")).toBe("5,7");
  });

  it("accepts product objects too (cart and wishlist pages)", async () => {
    const fetchMock = mockApi(pool(8));
    render(
      <ProductRecommendations
        excludeProducts={[
          { id: 9, name: "a", price: "1" },
          { id: 3, name: "b", price: "1" },
        ]}
      />
    );
    await waitFor(() => expect(screen.getAllByRole("article").length).toBeGreaterThan(0));
    const url = new URL(fetchMock.mock.calls[0][0] as string, "http://localhost");
    expect(url.searchParams.get("exclude")).toBe("3,9");
  });

  it("does not refetch or reshuffle when the exclusions change afterwards", async () => {
    const fetchMock = mockApi(pool(24));
    const { rerender } = render(<ProductRecommendations excludeIds={[1]} />);
    await waitFor(() => expect(screen.getAllByRole("article")).toHaveLength(4));
    const shown = screen.getAllByRole("article").map((el) => el.textContent);

    rerender(<ProductRecommendations excludeIds={[1, 2, 3]} />);
    await act(async () => {});
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(screen.getAllByRole("article").map((el) => el.textContent)).toEqual(shown);
  });

  it("never shows an excluded product even if the API returned it", async () => {
    mockApi([{ id: 1, name: "Excluded", price: "1" }, ...pool(5)]);
    render(<ProductRecommendations excludeIds={[1]} limit={4} />);
    await waitFor(() => expect(screen.getAllByRole("article")).toHaveLength(4));
    expect(screen.queryByText("Excluded")).toBeNull();
  });

  it("renders nothing when the request fails", async () => {
    global.fetch = jest.fn(async () => ({ ok: false, status: 500, json: async () => ({}) })) as unknown as typeof fetch;
    const spy = jest.spyOn(console, "error").mockImplementation(() => {});
    const { container } = render(<ProductRecommendations excludeIds={[]} />);
    await waitFor(() => expect(container.querySelector("section")).toBeNull());
    spy.mockRestore();
  });
});
