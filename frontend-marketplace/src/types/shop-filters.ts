/**
 * Sentinel max: omit `price_max` from API when unchanged so all products qualify.
 */
export const SHOP_PRICE_MAX_UNLIMITED = 50_000;

/** ``Product.storage`` filter: "" = all, else "frozen" / "ready". */
export type ShopStorageFilter = "" | "frozen" | "ready";

export interface ShopListingFilters {
  categories: number[];
  storage: ShopStorageFilter;
  /**
   * True when ``storage`` was set by the "Frozen" tile at the top of the shop (a tile like a
   * category, replaced by other tiles) rather than by the filter panel (a filter that stays).
   */
  storageTile: boolean;
  /** Only products that can be sent by post. */
  shipsByPost: boolean;
  /** `[min, max]` in GBP; omit from API query when `[0, SHOP_PRICE_MAX_UNLIMITED]`. */
  price: [number, number];
  inStock: boolean;
}

export const EMPTY_SHOP_FILTERS: ShopListingFilters = {
  categories: [],
  storage: "",
  storageTile: false,
  shipsByPost: false,
  price: [0, SHOP_PRICE_MAX_UNLIMITED],
  inStock: false,
};
