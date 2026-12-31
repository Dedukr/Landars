import { cache } from "react";
import type { ProductDetail } from "@/components/product/types";
import { getServerApiOriginForProductFetch } from "@/lib/serverProductMetadataFetch";
import { withLang } from "@/i18n/siteLanguage";
import type { Locale } from "@/i18n/locales";

export interface ServerProductResult {
  product: ProductDetail | null;
  /** The API answered 404 (unknown or inactive product). */
  notFound: boolean;
}

/** Seconds a server-rendered product may be reused; matches the API's browser cache. */
const SERVER_REVALIDATE_SECONDS = 30;
/** A slow API must not hold the whole page back: the client loads it instead. */
const SERVER_FETCH_TIMEOUT_MS = 4000;

/**
 * One product card for server rendering, shared by the page and ``generateMetadata``:
 * ``cache`` collapses their two calls into a single request per render. The card comes
 * back in the page's language (English text where a translation is missing).
 */
export const fetchProductForServer = cache(
  async (id: string, locale: Locale): Promise<ServerProductResult> => {
    // ``id`` is the page slug, or a numeric id from an old link.
    if (!/^[A-Za-z0-9_-]+$/.test(id)) return { product: null, notFound: true };
    const url = withLang(`${getServerApiOriginForProductFetch()}/api/products/${id}/`, locale);
    try {
      const res = await fetch(url, {
        headers: { Accept: "application/json" },
        next: { revalidate: SERVER_REVALIDATE_SECONDS },
        signal: AbortSignal.timeout(SERVER_FETCH_TIMEOUT_MS),
      });
      if (res.status === 404) return { product: null, notFound: true };
      if (!res.ok) return { product: null, notFound: false };
      return { product: (await res.json()) as ProductDetail, notFound: false };
    } catch {
      return { product: null, notFound: false };
    }
  }
);
