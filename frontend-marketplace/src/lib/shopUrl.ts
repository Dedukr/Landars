import { localizeHref } from "@/i18n/siteLanguage";

/**
 * Update the address bar for a shop filter change without asking Next for a new page.
 *
 * ``router.replace`` makes the App Router request the server component payload for the
 * new URL (a ``?_rsc=`` round trip) and re-render the route; for a filter that only
 * changes the listing's query string that work is pure overhead and the page visibly
 * waits on it. ``history.replaceState`` is integrated with Next: ``useSearchParams``
 * still updates, but nothing is fetched.
 */
export function replaceShopUrl(unlocalizedHref: string): void {
  if (typeof window === "undefined") return;
  // The address keeps its language (/ru/shop/...): a reload must not lose it.
  const href = localizeHref(unlocalizedHref);
  const current = window.location.pathname + window.location.search;
  if (current === href) return;
  window.history.replaceState(null, "", href);
}
