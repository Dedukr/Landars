/**
 * Dates for the order pages, in the visitor's language: pass the page's BCP 47 tag
 * (`useLocaleTag()`); the default is British English.
 */

export function formatOrderDateLong(
  dateString: string | null | undefined,
  locale: string = "en-GB"
): string | null {
  if (!dateString?.trim()) return null;
  try {
    const date = new Date(dateString);
    if (Number.isNaN(date.getTime())) return null;
    return date.toLocaleDateString(locale, {
      weekday: "long",
      day: "numeric",
      month: "long",
      year: "numeric",
    });
  } catch {
    return null;
  }
}

export function formatOrderDateShort(
  dateString: string | null | undefined,
  locale: string = "en-GB"
): string | null {
  if (!dateString?.trim()) return null;
  try {
    const date = new Date(dateString);
    if (Number.isNaN(date.getTime())) return null;
    return date.toLocaleDateString(locale, {
      day: "numeric",
      month: "short",
      year: "numeric",
    });
  } catch {
    return null;
  }
}

export function formatOrderDateTime(
  dateString: string | null | undefined,
  locale: string = "en-GB"
): string | null {
  if (!dateString?.trim()) return null;
  try {
    const date = new Date(dateString);
    if (Number.isNaN(date.getTime())) return null;
    return date.toLocaleString(locale, {
      day: "numeric",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return null;
  }
}
