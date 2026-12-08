import {
  selectCategoryTile,
  toggleStorageTile,
  togglePostTile,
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
