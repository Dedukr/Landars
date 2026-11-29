import type { ShopCategoryRecord } from "@/components/shop/ShopFilterPanelContent";
import { normalizeListResponse } from "@/components/shop/normalizeListResponse";
import { fetchJsonCached, peekJson } from "@/lib/jsonCache";
import { CATEGORY_FETCH_TIMEOUT_MS, FetchTimeoutError } from "@/utils/fetchWithTimeout";

const CATEGORIES_URL = "/api/categories/";
const CATEGORIES_TTL_MS = 5 * 60 * 1000;

/** Shelves already loaded in this tab (so returning to the shop shows them at once). */
export function peekCategories(): ShopCategoryRecord[] | undefined {
  const data = peekJson<unknown>(CATEGORIES_URL, CATEGORIES_TTL_MS);
  return data === undefined ? undefined : normalizeListResponse<ShopCategoryRecord>(data);
}

/** All shelves, from the shared cache when fresh. */
export async function fetchCategories(): Promise<ShopCategoryRecord[]> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new FetchTimeoutError()), CATEGORY_FETCH_TIMEOUT_MS);
  });
  try {
    const data = await Promise.race([
      fetchJsonCached<unknown>(CATEGORIES_URL, { maxAgeMs: CATEGORIES_TTL_MS }),
      timeout,
    ]);
    return normalizeListResponse<ShopCategoryRecord>(data);
  } finally {
    if (timer) clearTimeout(timer);
  }
}
