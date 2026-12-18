"use client";

import { useTranslations } from "next-intl";
import { AlertTriangle } from "lucide-react";
import type { UnavailableItem } from "@/lib/holidayApi";

interface UnavailableItemsNoticeProps {
  items: UnavailableItem[];
  /** Holiday the basket is for ("Christmas", "New Year"), or ``null`` for a regular order. */
  holidayName: string | null;
  onRemove: (productId: number) => void;
}

/**
 * Basket lines whose product stopped being available for the basket's order type
 * (the shop changed it after they were added). Checkout refuses them, so say so here.
 */
export default function UnavailableItemsNotice({
  items,
  holidayName,
  onRemove,
}: UnavailableItemsNoticeProps) {
  const t = useTranslations("cart.unavailable");
  if (items.length === 0) return null;
  const count = items.length;
  return (
    <div className="season-occasion-alert" role="alert">
      <AlertTriangle className="h-5 w-5 shrink-0" aria-hidden="true" />
      <div className="flex-1 min-w-0">
        <p className="font-semibold">
          {holidayName
            ? t("titleHoliday", { count, event: holidayName })
            : t("titleRegular", { count })}
        </p>
        <p className="text-sm opacity-80">
          {t("text", { count })}
        </p>
        <ul className="mt-2 space-y-1.5">
          {items.map((item) => (
            <li
              key={item.product_id}
              className="flex flex-wrap items-center justify-between gap-2 text-sm"
            >
              <span className="min-w-0 break-words font-medium">{item.name}</span>
              <button
                type="button"
                className="season-occasion-alert-btn"
                onClick={() => onRemove(item.product_id)}
              >
                {t("remove")}
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
