/**
 * Catalogue integrity. en.json is the source; ru.json and uk.json are written by
 * `python manage.py translate_messages` (backend) and may be corrected by hand, so this
 * guards hand edits too:
 *
 * - every message is valid ICU (a broken one would show a raw key on the page);
 * - a translation has the same arguments and rich-text tags as the English;
 * - Russian and Ukrainian plurals have one / few / many / other;
 * - no key exists only in a translation;
 * - once a language has been generated, every English key is translated (a key added
 *   without running the translator shows English on /ru or /ua).
 */
import {
  parse,
  TYPE,
  type MessageFormatElement,
} from "@formatjs/icu-messageformat-parser";
import en from "../../../messages/en.json";
import ru from "../../../messages/ru.json";
import uk from "../../../messages/uk.json";
import { flattenMessages, mergeWithFallback, type Messages } from "../messages";

const source = flattenMessages(en as Messages);
const translations = {
  ru: flattenMessages(ru as Messages),
  uk: flattenMessages(uk as Messages),
};

type Shape = { args: string[]; tags: string[]; plurals: Record<string, string[]> };

/** Argument names, tag names and plural categories used anywhere in a message. */
function shape(message: string): Shape {
  const args = new Set<string>();
  const tags = new Set<string>();
  const plurals: Record<string, string[]> = {};
  const walk = (elements: MessageFormatElement[]) => {
    for (const el of elements) {
      if (el.type === TYPE.tag) {
        tags.add(el.value);
        walk(el.children);
      } else if (el.type === TYPE.plural || el.type === TYPE.select) {
        args.add(el.value);
        if (el.type === TYPE.plural) plurals[el.value] = Object.keys(el.options).sort();
        for (const option of Object.values(el.options)) walk(option.value);
      } else if (
        el.type === TYPE.argument ||
        el.type === TYPE.number ||
        el.type === TYPE.date ||
        el.type === TYPE.time
      ) {
        args.add(el.value);
      }
    }
  };
  walk(parse(message));
  return { args: [...args].sort(), tags: [...tags].sort(), plurals };
}

describe("en.json", () => {
  it("has only non-empty, valid ICU messages", () => {
    const broken: string[] = [];
    for (const [key, message] of Object.entries(source)) {
      try {
        if (!message.trim()) throw new Error("empty");
        shape(message);
      } catch (error) {
        broken.push(`${key}: ${(error as Error).message}`);
      }
    }
    expect(broken).toEqual([]);
  });

  it("writes plurals with # or an argument, never a hard-coded number", () => {
    const suspicious = Object.entries(source)
      .filter(([, m]) => /\bone \{1 /.test(m))
      .map(([k]) => k);
    expect(suspicious).toEqual([]);
  });
});

describe.each(Object.entries(translations))("%s.json", (lang, catalogue) => {
  it("has no key that en.json lacks", () => {
    expect(Object.keys(catalogue).filter((key) => !(key in source))).toEqual([]);
  });

  it("keeps the arguments and tags of every English message", () => {
    const mismatched: string[] = [];
    for (const [key, message] of Object.entries(catalogue)) {
      if (!(key in source)) continue;
      try {
        const want = shape(source[key]);
        const got = shape(message);
        if (want.args.join() !== got.args.join() || want.tags.join() !== got.tags.join()) {
          mismatched.push(
            `${key}: expected {${want.args}} <${want.tags}>, got {${got.args}} <${got.tags}>`
          );
        }
      } catch (error) {
        mismatched.push(`${key}: ${(error as Error).message}`);
      }
    }
    expect(mismatched).toEqual([]);
  });

  it("gives every plural the four Slavic categories", () => {
    const incomplete: string[] = [];
    for (const [key, message] of Object.entries(catalogue)) {
      if (!(key in source)) continue;
      let plurals: Shape["plurals"];
      try {
        plurals = shape(message).plurals;
      } catch {
        continue; // invalid ICU: reported by the test above
      }
      for (const [arg, categories] of Object.entries(plurals)) {
        const missing = ["one", "few", "many", "other"].filter((c) => !categories.includes(c));
        if (missing.length) incomplete.push(`${key} {${arg}}: lacks ${missing.join(", ")}`);
      }
    }
    expect(incomplete).toEqual([]);
  });

  it("translates every key once the language has been generated", () => {
    if (Object.keys(catalogue).length === 0) return; // not generated yet: English fallback
    const missing = Object.keys(source).filter((key) => !catalogue[key]?.trim());
    const hint = "run `python manage.py translate_messages` (backend) and commit the result";
    expect({ lang, count: missing.length, first: missing.slice(0, 20), hint }).toEqual({
      lang,
      count: 0,
      first: [],
      hint,
    });
  });
});

describe("mergeWithFallback", () => {
  it("fills missing and empty translations with English, key by key", () => {
    const merged = mergeWithFallback(
      { cart: { title: "Basket", empty: "Empty" }, ok: "OK" },
      { cart: { title: "Корзина", empty: " " }, extra: "x" }
    );
    expect(merged).toEqual({ cart: { title: "Корзина", empty: "Empty" }, ok: "OK" });
  });
});
