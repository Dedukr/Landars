import type { ShopStorageFilter } from "@/types/shop-filters";

/** Parse category filters from shop URL query params. */
export function parseShopCategoryParams(
  searchParams: Pick<URLSearchParams, "get">
): number[] {
  const multi = searchParams.get("categories");
  if (multi) {
    return multi
      .split(",")
      .map((s) => parseInt(s.trim(), 10))
      .filter((n) => Number.isFinite(n) && n > 0);
  }

  const single = searchParams.get("category");
  if (single) {
    const n = parseInt(single, 10);
    if (Number.isFinite(n) && n > 0) return [n];
  }

  return [];
}

/** True when the shop URL filters by a category group. */
export function shopUsesCategoryGroupScope(
  searchParams: Pick<URLSearchParams, "get">
): boolean {
  return Boolean(searchParams.get("category_group")?.trim());
}

export function shopCategoryGroupIdFromParams(
  searchParams: Pick<URLSearchParams, "get">
): number | null {
  const raw = searchParams.get("category_group");
  if (!raw) return null;
  const n = parseInt(raw, 10);
  return Number.isFinite(n) && n > 0 ? n : null;
}

/** Stable key for effects when category query params change. */
export function shopCategoryParamKey(
  searchParams: Pick<URLSearchParams, "get">
): string {
  return (
    searchParams.get("categories") ??
    searchParams.get("category") ??
    ""
  );
}

/** Shop links with trailing slash (matches Next `trailingSlash: true`). */
export function buildShopCategoryHref(options: {
  categoryId?: number;
  categoryIds?: readonly number[];
}): string {
  const { categoryId, categoryIds } = options;
  if (categoryIds?.length) {
    return `/shop/?categories=${categoryIds.join(",")}`;
  }
  if (categoryId != null && categoryId > 0) {
    return `/shop/?category=${categoryId}`;
  }
  return "/shop/";
}

/** ``?storage=frozen`` / ``?storage=ready`` from the shop URL ("" when absent). */
export function parseShopStorageParam(
  searchParams: Pick<URLSearchParams, "get">
): ShopStorageFilter {
  const raw = searchParams.get("storage")?.trim().toLowerCase();
  return raw === "frozen" || raw === "ready" ? raw : "";
}

/** ``?ships_by_post=1`` from the shop URL. */
export function parseShopShipsByPostParam(
  searchParams: Pick<URLSearchParams, "get">
): boolean {
  return searchParams.get("ships_by_post") === "1";
}

/** Shop URL with category filter and optional search query. */
export function buildShopListingHref(options: {
  categoryIds?: number[];
  categoryGroupId?: number;
  storage?: ShopStorageFilter;
  shipsByPost?: boolean;
  q?: string;
}): string {
  const params = new URLSearchParams();
  if (options.categoryGroupId != null && options.categoryGroupId > 0) {
    params.set("category_group", String(options.categoryGroupId));
  } else {
    const ids = options.categoryIds ?? [];
    if (ids.length === 1) params.set("category", String(ids[0]));
    else if (ids.length > 1) params.set("categories", ids.join(","));
  }
  if (options.storage) params.set("storage", options.storage);
  if (options.shipsByPost) params.set("ships_by_post", "1");
  const q = options.q?.trim();
  if (q) params.set("q", q);
  const qs = params.toString();
  return qs ? `/shop/?${qs}` : "/shop/";
}
