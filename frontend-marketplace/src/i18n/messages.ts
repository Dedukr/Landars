/** Message catalogue helpers shared by the request config and the parity test. */

export type Messages = { [key: string]: string | Messages };

/**
 * `translated` laid over `fallback`, key by key: a string that is missing or empty in the
 * translation shows the English one instead of a raw key. The parity test keeps this for
 * emergencies only (a key added without running the translator).
 */
export function mergeWithFallback(fallback: Messages, translated: Messages): Messages {
  const result: Messages = {};
  for (const [key, value] of Object.entries(fallback)) {
    const other = translated[key];
    if (typeof value === "string") {
      result[key] = typeof other === "string" && other.trim() !== "" ? other : value;
    } else {
      result[key] = mergeWithFallback(
        value,
        other && typeof other === "object" ? other : {}
      );
    }
  }
  return result;
}

/** Flatten to dotted keys: { cart: { title: "Cart" } } -> { "cart.title": "Cart" }. */
export function flattenMessages(messages: Messages, prefix = ""): Record<string, string> {
  const flat: Record<string, string> = {};
  for (const [key, value] of Object.entries(messages)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (typeof value === "string") flat[path] = value;
    else Object.assign(flat, flattenMessages(value, path));
  }
  return flat;
}
