import React from "react";
import { render, screen } from "@testing-library/react";
import ShopProductTile from "@/components/shop/ShopProductTile";
import type { ShopCatalogProduct } from "@/lib/shopCatalogClient";
import type { ProductOption } from "@/components/product/types";

const renders: Record<number, number> = {};

jest.mock("@/components/shop/ShopProductCard", () => ({
  ShopProductCard: ({
    product,
    cartItemQuantity,
    inWishlist,
  }: {
    product: { id: number; name: string; slug?: string | null };
    cartItemQuantity: number;
    inWishlist: boolean;
  }) => {
    renders[product.id] = (renders[product.id] ?? 0) + 1;
    return (
      <article data-testid={`card-${product.id}`}>
        {product.name} qty={cartItemQuantity} wish={String(inWishlist)} slug={product.slug ?? ""}
      </article>
    );
  },
}));

const option = (id: number, filling: string): ProductOption => ({
  id,
  slug: `dish-${id}`,
  name: `Dish ${filling}`,
  filling,
  size: "",
  storage: "frozen",
  storage_label: "Frozen",
  price: "5.00",
});

const single = (id: number): ShopCatalogProduct => ({ id, name: `Single ${id}`, price: "5.00" });
const card = (id: number, ids: number[]): ShopCatalogProduct => ({
  ...single(id),
  name: `Card ${id}`,
  family: { id: 1, name: "Card", filling_label: "Filling", size_label: "Size" },
  options: ids.map((i) => option(i, `F${i}`)),
});

const actions = {
  onRequireSignIn: jest.fn(),
  addToCart: jest.fn(),
  removeFromCart: jest.fn(),
  addToWishlist: jest.fn(),
  removeFromWishlist: jest.fn(),
};

const USER = { id: 1 };

function Tile(props: {
  product: ShopCatalogProduct;
  quantityById: ReadonlyMap<number, number>;
  wishlistIds?: ReadonlySet<number>;
}) {
  return (
    <ShopProductTile
      user={USER}
      wishlistIds={props.wishlistIds ?? new Set()}
      {...actions}
      {...props}
    />
  );
}

beforeEach(() => {
  for (const key of Object.keys(renders)) delete renders[Number(key)];
});

describe("ShopProductTile", () => {
  it("shows its own basket quantity and wishlist state", () => {
    render(
      <Tile
        product={single(1)}
        quantityById={new Map([[1, 3]])}
        wishlistIds={new Set([1])}
      />
    );
    expect(screen.getByTestId("card-1")).toHaveTextContent("qty=3 wish=true");
  });

  it("does not re-render when the basket changes for a different product", () => {
    const product = single(1);
    const { rerender } = render(<Tile product={product} quantityById={new Map()} />);
    expect(renders[1]).toBe(1);

    rerender(<Tile product={product} quantityById={new Map([[999, 2]])} />);
    rerender(
      <Tile product={product} quantityById={new Map([[999, 2]])} wishlistIds={new Set([555])} />
    );
    expect(renders[1]).toBe(1);
  });

  it("re-renders when its own product's quantity or wishlist state changes", () => {
    const product = single(1);
    const { rerender } = render(<Tile product={product} quantityById={new Map()} />);
    rerender(<Tile product={product} quantityById={new Map([[1, 1]])} />);
    expect(renders[1]).toBe(2);
    expect(screen.getByTestId("card-1")).toHaveTextContent("qty=1");

    rerender(
      <Tile product={product} quantityById={new Map([[1, 1]])} wishlistIds={new Set([1])} />
    );
    expect(renders[1]).toBe(3);
    expect(screen.getByTestId("card-1")).toHaveTextContent("wish=true");
  });

  it("a card reacts to any of its versions being in the basket, and starts on that one", () => {
    const product = card(10, [10, 11, 12]);
    const { rerender } = render(<Tile product={product} quantityById={new Map()} />);
    expect(renders[10]).toBe(1);

    rerender(<Tile product={product} quantityById={new Map([[12, 2]])} />);
    // The default version is replaced by the one already in the basket, link included.
    expect(screen.getByTestId("card-12")).toHaveTextContent("qty=2");
    expect(screen.getByTestId("card-12")).toHaveTextContent("slug=dish-12");
  });

  it("ignores changes for versions that belong to another card", () => {
    const product = card(10, [10, 11]);
    const { rerender } = render(<Tile product={product} quantityById={new Map()} />);
    rerender(<Tile product={product} quantityById={new Map([[50, 1], [51, 1]])} />);
    expect(renders[10]).toBe(1);
  });
});
