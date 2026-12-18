import { hasLocale } from "next-intl";
import { getRequestConfig } from "next-intl/server";
import en from "../../messages/en.json";
import { routing } from "./routing";
import { mergeWithFallback, type Messages } from "./messages";
import { DEFAULT_LOCALE, type Locale } from "./locales";

const loaders: Record<Locale, () => Promise<Messages>> = {
  en: async () => en as Messages,
  ru: async () => (await import("../../messages/ru.json")).default as Messages,
  uk: async () => (await import("../../messages/uk.json")).default as Messages,
};

export default getRequestConfig(async ({ requestLocale }) => {
  const requested = await requestLocale;
  const locale: Locale = hasLocale(routing.locales, requested) ? requested : DEFAULT_LOCALE;
  const messages =
    locale === DEFAULT_LOCALE
      ? (en as Messages)
      : mergeWithFallback(en as Messages, await loaders[locale]());

  return {
    locale,
    messages,
    timeZone: "Europe/London",
  };
});
