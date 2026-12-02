"use client";

import { AlertTriangle } from "lucide-react";
import type { UnavailableItem } from "@/lib/holidayApi";

interface UnavailableItemsNoticeProps {
  items: UnavailableItem[];
  /** Order type the basket is for: "Christmas", "New Year" or "regular". */
  orderTypeName: string;
  onRemove: (productId: number) => void;
}

/**
 * Basket lines whose product stopped being available for the basket's order type
 * (the shop changed it after they were added). Checkout refuses them, so say so here.
 */
export default function UnavailableItemsNotice({
  items,
  orderTypeName,
  onRemove,
}: UnavailableItemsNoticeProps) {
  if (items.length === 0) return null;
  return (
    <div className="season-occasion-alert" role="alert">
      <AlertTriangle className="h-5 w-5 shrink-0" aria-hidden="true" />
      <div className="flex-1 min-w-0">
        <p className="font-semibold">
          {items.length === 1
            ? "One item isn't available for"
            : `${items.length} items aren't available for`}{" "}
          {orderTypeName} orders
        </p>
        <p className="text-sm opacity-80">
          Remove {items.length === 1 ? "it" : "them"} before you check out, or switch
          your order type above.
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
                Remove
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
