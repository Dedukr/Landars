/**
 * The category tiles at the top of the shop work like a switch: one choice at a time.
 * A category and "Delivery by post" replace each other, instead of stacking like the
 * checkboxes in the filter panel.
 */
export interface TileSelection {
  categories: number[];
  shipsByPost: boolean;
}

/** A category tile was chosen (or cleared with ``[]``): "Delivery by post" goes off. */
export function selectCategoryTile(categoryIds: number[]): TileSelection {
  return { categories: categoryIds, shipsByPost: false };
}

/**
 * The "Delivery by post" tile was clicked. Turning it on clears the category choice;
 * turning it off leaves the categories alone.
 */
export function togglePostTile(current: TileSelection): TileSelection {
  if (current.shipsByPost) {
    return { categories: current.categories, shipsByPost: false };
  }
  return { categories: [], shipsByPost: true };
}
