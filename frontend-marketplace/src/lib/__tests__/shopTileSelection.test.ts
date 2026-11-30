import { selectCategoryTile, togglePostTile } from "@/lib/shopTileSelection";

describe("category tiles act as a switch with Delivery by post", () => {
  it("choosing a category turns Delivery by post off", () => {
    expect(selectCategoryTile([5])).toEqual({ categories: [5], shipsByPost: false });
  });

  it("clearing the chosen category also leaves Delivery by post off", () => {
    expect(selectCategoryTile([])).toEqual({ categories: [], shipsByPost: false });
  });

  it("turning Delivery by post on clears the chosen category", () => {
    expect(togglePostTile({ categories: [5], shipsByPost: false })).toEqual({
      categories: [],
      shipsByPost: true,
    });
  });

  it("turning Delivery by post off keeps whatever categories are chosen", () => {
    expect(togglePostTile({ categories: [5], shipsByPost: true })).toEqual({
      categories: [5],
      shipsByPost: false,
    });
    expect(togglePostTile({ categories: [], shipsByPost: true })).toEqual({
      categories: [],
      shipsByPost: false,
    });
  });
});
