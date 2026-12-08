import type { ShopStorageFilter } from "@/types/shop-filters";

/**
 * The tiles at the top of the shop work like a switch: one choice at a time. A category,
 * "Delivery by post" and "Frozen" replace each other, instead of stacking like the
 * checkboxes in the filter panel.
 *
 * "Frozen" is a tile like a category, but it is carried by the storage filter (the same
 * one as "Fresh or frozen" in the filter panel). ``storageTile`` says the tile set it: only
 * then does another tile take it away. Set from the panel, it is a filter that stays on top
 * of whichever tile is chosen.
 */
export interface TileSelection {
  categories: number[];
  shipsByPost: boolean;
  storage: ShopStorageFilter;
  /** True while the storage filter was set by a storage tile ("Frozen"). */
  storageTile: boolean;
}

/** The storage filter after another tile replaced the current one. */
function withoutStorageTile(current: TileSelection): Pick<TileSelection, "storage" | "storageTile"> {
  return current.storageTile
    ? { storage: "", storageTile: false }
    : { storage: current.storage, storageTile: false };
}

/**
 * A category tile was chosen (or cleared with ``[]``): "Delivery by post" goes off, and so
 * does "Frozen" if the tile turned it on.
 */
export function selectCategoryTile(current: TileSelection, categoryIds: number[]): TileSelection {
  return { categories: categoryIds, shipsByPost: false, ...withoutStorageTile(current) };
}

/**
 * The "Delivery by post" tile was clicked. Turning it on clears the other tiles; turning
 * it off leaves the categories alone.
 */
export function togglePostTile(current: TileSelection): TileSelection {
  if (current.shipsByPost) {
    return { ...current, shipsByPost: false };
  }
  return { categories: [], shipsByPost: true, ...withoutStorageTile(current) };
}

/**
 * A storage tile ("Frozen") was clicked. Turning it on clears the other tiles and sets the
 * storage filter (whatever the panel had); clicking it again turns the filter off.
 */
export function toggleStorageTile(
  current: TileSelection,
  storage: Exclude<ShopStorageFilter, "">
): TileSelection {
  if (current.storageTile && current.storage === storage) {
    return { ...current, storage: "", storageTile: false };
  }
  return { categories: [], shipsByPost: false, storage, storageTile: true };
}
