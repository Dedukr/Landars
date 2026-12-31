"use client";

import { useMemo } from "react";
import { useTranslations } from "next-intl";
import { jerkyPromoPillCounts, jerkyPromoUnitsToNudge } from "@/lib/jerkyPromo";

/**
 * Storefront wording of the Jerky 5+1 promotion in the visitor's language.
 * The server sends its own (already translated) label, badge and description when it
 * has them; these are the fallbacks and the lines built on the client.
 */
export function usePromoText() {
  const t = useTranslations("promo");
  // One object per language, so callers can list it in their hook dependencies.
  return useMemo(() => ({
    label: t("label"),
    description: t("description"),
    /** "Add 2 more for another free jerky", or ``null`` when no free unit is close. */
    nudge(unitsToNextFree: number): string | null {
      const count = jerkyPromoUnitsToNudge(unitsToNextFree);
      return count === null ? null : t("nudge", { count });
    },
    /** Badge such as "5 + 1 FREE". */
    pill(groupSize?: number | null, freePerGroup?: number | null): string {
      const { paid, free } = jerkyPromoPillCounts(groupSize, freePerGroup);
      return t("pill", { paid: String(paid), free: String(free) });
    },
    /** Discount row such as "Jerky 5+1 offer (2 free)". */
    row(freeUnits: number, label?: string | null): string {
      const name = label?.trim() || t("label");
      return Number.isFinite(freeUnits) && freeUnits > 0
        ? t("rowWithFree", { label: name, count: freeUnits })
        : t("row", { label: name });
    },
  }), [t]);
}
