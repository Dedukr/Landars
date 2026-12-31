"use client";

import { useLocale } from "next-intl";
import { isLocale, LOCALE_TAGS } from "@/i18n/locales";

/**
 * BCP 47 tag of the page's language ("en-GB", "ru-RU", "uk-UA") for `Intl` and
 * `toLocaleDateString`. Staff pages render in English, so they get "en-GB".
 */
export function useLocaleTag(): string {
  const locale = useLocale();
  return isLocale(locale) ? LOCALE_TAGS[locale] : LOCALE_TAGS.en;
}
