import {
  selectCategoryTile,
  toggleStorageTile,
  togglePostTile,
  shopListingHrefForFilters,
  type TileSelection,
} from "@/lib/shopTileSelection";

const none: TileSelection = { categories: [], shipsByPost: false, storage: "", storageTile: false };
const frozenTile: TileSelection = { ...none, storage: "frozen", storageTile: true };
const frozenFromPanel: TileSelection = { ...none, storage: "frozen" };

describe("category tiles act as a switch with Delivery by post", () => {
  it("choosing a category turns Delivery by post off", () => {
    expect(selectCategoryTile({ ...none, shipsByPost: true }, [5])).toEqual({
      ...none,
      categories: [5],
    });
  });

  it("clearing the chosen category also leaves Delivery by post off", () => {
    expect(selectCategoryTile({ ...none, categories: [5] }, [])).toEqual(none);
  });

  it("turning Delivery by post on clears the chosen category", () => {
    expect(togglePostTile({ ...none, categories: [5] })).toEqual({ ...none, shipsByPost: true });
  });

  it("turning Delivery by post off keeps whatever categories are chosen", () => {
    expect(togglePostTile({ ...none, categories: [5], shipsByPost: true })).toEqual({
      ...none,
      categories: [5],
    });
    expect(togglePostTile({ ...none, shipsByPost: true })).toEqual(none);
  });
});

describe("the Frozen tile is a tile like a category", () => {
  it("turning it on clears the other tiles and filters by frozen", () => {
    expect(
      toggleStorageTile({ ...none, categories: [5], shipsByPost: true }, "frozen")
    ).toEqual(frozenTile);
  });

  it("turning it on overrides the panel's storage choice", () => {
    expect(toggleStorageTile({ ...none, storage: "ready" }, "frozen")).toEqual(frozenTile);
    expect(toggleStorageTile(frozenFromPanel, "frozen")).toEqual(frozenTile);
  });

  it("clicking it again turns the frozen filter off", () => {
    expect(toggleStorageTile(frozenTile, "frozen")).toEqual(none);
  });

  it("another tile replaces it, frozen filter included", () => {
    expect(selectCategoryTile(frozenTile, [5])).toEqual({ ...none, categories: [5] });
    expect(togglePostTile(frozenTile)).toEqual({ ...none, shipsByPost: true });
  });

  it("frozen chosen in the filter panel stays on when a tile is chosen", () => {
    expect(selectCategoryTile(frozenFromPanel, [5])).toEqual({
      ...frozenFromPanel,
      categories: [5],
    });
    expect(togglePostTile(frozenFromPanel)).toEqual({ ...frozenFromPanel, shipsByPost: true });
  });
});

describe("shopListingHrefForFilters (addresses written by the filter panel)", () => {
  const groups = [
    { id: 3, storage_filter: "" },
    { id: 2, storage_filter: "frozen" },
  ];

  it("keeps the Frozen tile's group while the tile is on (e.g. after a price change)", () => {
    expect(shopListingHrefForFilters(frozenTile, "", groups)).toBe(
      "/shop/?category_group=2&storage=frozen"
    );
  });

  it("writes a panel storage choice as a plain filter", () => {
    expect(shopListingHrefForFilters(frozenFromPanel, "", groups)).toBe("/shop/?storage=frozen");
    expect(shopListingHrefForFilters({ ...none, storage: "ready" }, "", groups)).toBe(
      "/shop/?storage=ready"
    );
  });

  it("writes categories and search, and the bare shop when nothing is chosen", () => {
    expect(
      shopListingHrefForFilters({ ...none, categories: [5], storage: "frozen" }, "beef", groups)
    ).toBe("/shop/?category=5&storage=frozen&q=beef");
    expect(shopListingHrefForFilters(none, "", groups)).toBe("/shop/");
  });

  it("falls back to a plain filter while the groups are not loaded yet", () => {
    expect(shopListingHrefForFilters(frozenTile, "", [])).toBe("/shop/?storage=frozen");
  });
});
