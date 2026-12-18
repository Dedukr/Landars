import { LOCALE_PREFIXES, localeFromPathname, type Locale } from "./locales";

/** Request header the API reads the customer's language from (see backend/localization). */
export const SITE_LANGUAGE_HEADER = "X-Site-Language";

/**
 * Language of the page this code runs on, read from the address (/ru/... -> "ru").
 *
 * Null on the server and on staff pages (/admin-panel, /festival...), which therefore never
 * send a language: the API answers them in English and a staff account's language setting
 * is left alone.
 */
export function currentSiteLanguage(): Locale | null {
  if (typeof window === "undefined") return null;
  return localeFromPathname(window.location.pathname);
}

/**
 * `url` with `lang=<locale>` in its query string, for public catalogue reads (products,
 * shelves, holidays). The language goes into the address rather than only a header so
 * every cache keyed by address (browser, CDN, the in-tab JSON cache, Next's fetch cache)
 * keeps one copy per language.
 */
export function withLang(url: string, locale: Locale | null = currentSiteLanguage()): string {
  if (!locale) return url;
  const hashAt = url.indexOf("#");
  const hash = hashAt >= 0 ? url.slice(hashAt) : "";
  const base = hashAt >= 0 ? url.slice(0, hashAt) : url;
  const queryAt = base.indexOf("?");
  const path = queryAt >= 0 ? base.slice(0, queryAt) : base;
  const params = new URLSearchParams(queryAt >= 0 ? base.slice(queryAt + 1) : "");
  params.set("lang", locale);
  return `${path}?${params.toString()}${hash}`;
}

/**
 * `href` ("/shop/?category=3") under the current page's language ("/ru/shop/?category=3"),
 * for code that writes the address bar itself (history.replaceState) instead of going
 * through the locale-aware router. Unchanged on staff pages and on the server.
 */
export function localizeHref(href: string): string {
  const locale = currentSiteLanguage();
  if (!locale || !href.startsWith("/")) return href;
  return `${LOCALE_PREFIXES[locale]}${href}`;
}
