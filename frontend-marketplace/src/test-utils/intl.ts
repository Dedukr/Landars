/**
 * English translators for unit tests of helpers that build customer-facing text
 * through a `t` function. They use the real `messages/en.json`, so a test that checks
 * wording checks what the site shows.
 */
import { createTranslator } from "next-intl";
import en from "../../messages/en.json";

type Values = Record<string, string | number>;

export function enTranslator(namespace: string): (key: string, values?: Values) => string {
  const t = createTranslator({ locale: "en", messages: en, namespace: namespace as never });
  return (key, values) => (t as unknown as (k: string, v?: Values) => string)(key, values);
}
