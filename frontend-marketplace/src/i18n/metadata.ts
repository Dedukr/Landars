import type { Metadata } from "next";
import { LOCALES, LOCALE_PREFIXES, LOCALE_TAGS, type Locale } from "./locales";

/** Page titles read "<page> | Landar's Food" in every language. */
export const TITLE_TEMPLATE = "%s | Landar's Food";

/**
 * `alternates` for a storefront page: its canonical address in this language and the
 * same page in the other two (hreflang), so search engines index each language once
 * and show customers the one they read. `path` is the address without a language ("/shop/").
 */
export function localizedAlternates(path: string, locale: Locale): Metadata["alternates"] {
  const clean = path === "/" ? "/" : `/${path.replace(/^\/+|\/+$/g, "")}/`;
  const at = (l: Locale) => `${LOCALE_PREFIXES[l]}${clean}`;
  const languages: Record<string, string> = {};
  for (const l of LOCALES) languages[LOCALE_TAGS[l]] = at(l);
  languages["x-default"] = at("en");
  return { canonical: at(locale), languages };
}

/** Public origin of the site, for absolute canonical / hreflang addresses. */
export function siteOrigin(): URL | undefined {
  const configured = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "").trim();
  try {
    return configured ? new URL(configured) : undefined;
  } catch {
    return undefined;
  }
}
