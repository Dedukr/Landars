/**
 * Product list query strings are built by callers (shop filters, home sections, etc.).
 * This helper adds the one thing every listing shares: the order type. ``occasionId``
 * is the open holiday event the customer is ordering for (null / undefined = a regular
 * order), so Christmas / New Year only products appear exactly when they can be ordered.
 * It does not inject category filters.
 */
export function scopeProductsQueryString(
  queryString: string,
  occasionId?: number | null
): string {
  if (occasionId == null || !Number.isFinite(occasionId) || occasionId <= 0) {
    return queryString;
  }
  const params = new URLSearchParams(queryString);
  params.set("holiday_event", String(occasionId));
  return params.toString();
}
