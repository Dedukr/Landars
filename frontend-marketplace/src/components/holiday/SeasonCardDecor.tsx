"use client";

import { useSeason } from "@/contexts/SeasonContext";
import { holidayUnitPrice, percentOf } from "@/lib/holidayApi";

/**
 * Holiday rate (%) for the order type the customer is shopping for: 0 for a
 * regular order or a parcel (post) basket.
 *
 * Once the customer picks a holiday (Christmas / New Year) every price they see
 * already includes the holiday rate, so prices show that single figure instead
 * of the regular one.
 */
export function useSeasonPercent(): number {
  const { occasion, cartIsPost } = useSeason();
  if (!occasion || cartIsPost) return 0;
  return percentOf(occasion);
}

/** A unit price with the holiday rate applied (unchanged when percent is 0). */
export function applySeasonPercent(price: number, percent: number): number {
  if (!percent || !Number.isFinite(price)) return price;
  return holidayUnitPrice(price, percent);
}

/** The unit price to show for the current order type. */
export function useSeasonPrice(price: number): number {
  return applySeasonPercent(price, useSeasonPercent());
}
