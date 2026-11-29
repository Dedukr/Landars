import type { ProductDetail, ProductOption } from "@/components/product/types";
import {
  fetchJsonCached,
  jsonAge,
  peekJson,
  prefetchJson,
  seedJson,
  shouldSkipPrefetch,
  whenIdle,
} from "@/lib/jsonCache";

/** A product card seen in this tab stays usable this long (it is revalidated sooner). */
export const PRODUCT_DETAIL_TTL_MS = 5 * 60 * 1000;
/** Older than this, a cached card is shown at once and refreshed in the background. */
export const PRODUCT_DETAIL_REVALIDATE_MS = 20 * 1000;
/** At most this many other versions are warmed up in the background. */
const MAX_SIBLING_PREFETCH = 12;

export function productDetailUrl(id: number | string): string {
  return `/api/products/${id}/`;
}

export function peekProductDetail(id: number): ProductDetail | undefined {
  return peekJson<ProductDetail>(productDetailUrl(id), PRODUCT_DETAIL_TTL_MS);
}

export function productDetailAge(id: number): number | undefined {
  return jsonAge(productDetailUrl(id));
}

export function seedProductDetail(product: ProductDetail): void {
  seedJson(productDetailUrl(product.id), product);
}

export function fetchProductDetail(
  id: number,
  options: { signal?: AbortSignal; force?: boolean } = {}
): Promise<ProductDetail> {
  return fetchJsonCached<ProductDetail>(productDetailUrl(id), {
    ...options,
    maxAgeMs: PRODUCT_DETAIL_TTL_MS,
  });
}

/**
 * Warm the other versions of this card (the fillings / sizes / storage choices the
 * visitor is about to pick between) once the browser is idle, so choosing one swaps the
 * photos, text and price in the same frame.
 */
export function prefetchSiblingDetails(product: ProductDetail): () => void {
  const ids = (product.options ?? [])
    .map((option) => option.id)
    .filter((id) => id !== product.id)
    .slice(0, MAX_SIBLING_PREFETCH);
  if (!ids.length || shouldSkipPrefetch()) return () => {};
  return whenIdle(() => {
    for (const id of ids) {
      prefetchJson(productDetailUrl(id), PRODUCT_DETAIL_TTL_MS);
    }
  });
}

/**
 * What the page can already show for another version of the same card before its full
 * record arrives: the card's option row carries name, price, storage, photo and a text
 * preview. Everything card-level (title, shelves, labels, the options themselves) stays.
 */
export function optimisticVersion(
  base: ProductDetail,
  option: ProductOption
): ProductDetail {
  const samePromo = (option.promo_group ?? "") === (base.promo_group ?? "");
  return {
    ...base,
    id: option.id,
    name: option.name,
    price: option.price,
    description: option.description ?? undefined,
    storage: option.storage,
    storage_label: option.storage_label,
    filling: option.filling,
    size: option.size,
    ships_by_post: option.ships_by_post,
    promo_group: option.promo_group ?? "",
    promo: samePromo ? base.promo : null,
    primary_image: option.primary_image ?? null,
    image_url: null,
    images: option.primary_image ? [option.primary_image] : [],
  };
}

const PRODUCT_PATH = /^\/product\/(\d+)\/?$/;

/** ``/product/123/`` → ``123`` (``null`` for any other path). */
export function productIdFromPath(pathname: string | null | undefined): number | null {
  const match = pathname ? PRODUCT_PATH.exec(pathname) : null;
  return match ? Number(match[1]) : null;
}

/** Swap the address bar to another version of the card without a Next navigation. */
export function replaceProductUrl(id: number): void {
  if (typeof window === "undefined") return;
  const href = `/product/${id}/`;
  if (window.location.pathname === href) return;
  window.history.replaceState(null, "", href);
}
