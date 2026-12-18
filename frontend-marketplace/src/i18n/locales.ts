/**
 * The three storefront languages. Plain data, safe to import anywhere (middleware,
 * server components, client components, plain utils, Jest).
 *
 * Locale codes are ISO 639-1 ("uk" is Ukrainian); the Ukrainian address prefix is "/ua",
 * which is what customers expect to see. The backend accepts both.
 */
export const LOCALES = ["en", "ru", "uk"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "en";

/** Address prefix of each locale ("/ua" for Ukrainian). */
export const LOCALE_PREFIXES: Record<Locale, string> = {
  en: "/en",
  ru: "/ru",
  uk: "/ua",
};

/** Each language's name written in that language, for the switcher. */
export const LOCALE_NATIVE_NAMES: Record<Locale, string> = {
  en: "English",
  ru: "Русский",
  uk: "Українська",
};

/** Short label for the compact switcher button. */
export const LOCALE_SHORT_LABELS: Record<Locale, string> = {
  en: "EN",
  ru: "RU",
  uk: "UA",
};

/** BCP 47 tags for Intl (dates, numbers) and <html lang>, `og:locale`, hreflang. */
export const LOCALE_TAGS: Record<Locale, string> = {
  en: "en-GB",
  ru: "ru-RU",
  uk: "uk-UA",
};

export function isLocale(value: unknown): value is Locale {
  return typeof value === "string" && (LOCALES as readonly string[]).includes(value);
}

/** The locale an address belongs to ("/ua/shop" -> "uk"), or null for staff pages. */
export function localeFromPathname(pathname: string | null | undefined): Locale | null {
  const segment = (pathname ?? "").split("/")[1] ?? "";
  for (const locale of LOCALES) {
    if (LOCALE_PREFIXES[locale] === `/${segment}`) return locale;
  }
  return null;
}

/**
 * `path` without its language prefix ("/ru/orders?x=1" -> "/orders?x=1", "/ua" -> "/"),
 * for values handed to the locale-aware router, which adds the prefix itself: pushing
 * "/ru/orders" through it would give "/ru/ru/orders". Other paths are returned unchanged.
 */
export function stripLocalePrefix(path: string): string {
  const cut = path.search(/[?#]/);
  const pathname = cut >= 0 ? path.slice(0, cut) : path;
  const suffix = cut >= 0 ? path.slice(cut) : "";
  const locale = localeFromPathname(pathname);
  if (!locale) return path;
  // localeFromPathname matched the whole first segment, so the rest is "" or "/...".
  return (pathname.slice(LOCALE_PREFIXES[locale].length) || "/") + suffix;
}
