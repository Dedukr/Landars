import { defineRouting } from "next-intl/routing";
import { DEFAULT_LOCALE, LOCALES, LOCALE_PREFIXES } from "./locales";

/**
 * Every storefront address carries its language: /en/shop, /ru/shop, /ua/shop.
 *
 * An address without one (/shop, an old bookmark, a link in an old email) is redirected:
 *  1. to the language the customer picked before (NEXT_LOCALE cookie, kept for a year);
 *  2. else to the browser's language when it is Russian or Ukrainian;
 *  3. else to English.
 *
 * Staff pages (/admin-panel, /festival, /festival-menu) are not localized and never pass
 * through this routing: see the matcher in src/middleware.ts.
 */
export const routing = defineRouting({
  locales: LOCALES,
  defaultLocale: DEFAULT_LOCALE,
  localePrefix: {
    mode: "always",
    prefixes: { uk: LOCALE_PREFIXES.uk },
  },
  localeCookie: {
    // An explicit choice outlives the session: a returning customer lands in their language.
    maxAge: 60 * 60 * 24 * 365,
  },
});
