"use client";

import { useState } from "react";
import { toast } from "sonner";
import { useSeason } from "@/contexts/SeasonContext";
import {
  eventsForProduct,
  festiveAvailabilityLabel,
  productAvailableForOccasion,
  type ProductAvailability,
} from "@/lib/holidayApi";

/** ``pendingId`` while switching back to a regular order (event ids are positive). */
const REGULAR_PENDING = 0;

interface ProductOrderTypeNoticeProps {
  availableFor: ProductAvailability | string | null | undefined;
  className?: string;
}

/**
 * Shown on a product the customer's current order type can't include (a direct link,
 * a wishlist entry): says why, and offers to switch to an order type that can (an open
 * festive one, or back to a regular order for a regular-only product).
 * Renders nothing for products the current order type can order.
 */
export default function ProductOrderTypeNotice({
  availableFor,
  className = "",
}: ProductOrderTypeNoticeProps) {
  const { events, occasion, occasionReady, setOccasion } = useSeason();
  const [pendingId, setPendingId] = useState<number | null>(null);

  if (!occasionReady || productAvailableForOccasion(availableFor, occasion)) {
    return null;
  }

  const regularOnly = availableFor === "regular";
  const label = regularOnly ? "regular" : (festiveAvailabilityLabel(availableFor) ?? "festive");
  const targets = eventsForProduct(availableFor, events);

  /** ``eventId`` null switches back to a regular order. */
  async function switchTo(eventId: number | null) {
    if (pendingId !== null) return;
    setPendingId(eventId ?? REGULAR_PENDING);
    const result = await setOccasion(eventId);
    setPendingId(null);
    if (!result.ok && !result.cancelled) toast.error(result.error);
  }

  return (
    <div
      role="status"
      className={`rounded-xl border px-4 py-3 text-sm ${className}`.trim()}
      style={{
        background: "var(--info-bg)",
        borderColor: "var(--info-border)",
        color: "var(--info-text)",
      }}
    >
      <p className="font-semibold">
        Available for {label} orders only
        {occasion ? ` — you are ordering for ${occasion.name}.` : "."}
      </p>
      {regularOnly ? (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span>Switch to a regular order to add it to your basket:</span>
          <button
            type="button"
            disabled={pendingId !== null}
            onClick={() => void switchTo(null)}
            className="min-h-9 rounded-full px-3 text-sm font-semibold disabled:opacity-60"
            style={{
              background: "var(--btn-primary)",
              color: "var(--btn-primary-fg)",
            }}
          >
            {pendingId === REGULAR_PENDING ? "Switching…" : "Order as regular"}
          </button>
        </div>
      ) : targets.length > 0 ? (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span>Switch your order type to add it to your basket:</span>
          {targets.map((event) => (
            <button
              key={event.id}
              type="button"
              disabled={pendingId !== null}
              onClick={() => void switchTo(event.id)}
              className="min-h-9 rounded-full px-3 text-sm font-semibold disabled:opacity-60"
              style={{
                background: "var(--btn-primary)",
                color: "var(--btn-primary-fg)",
              }}
            >
              {pendingId === event.id ? "Switching…" : `Order for ${event.name}`}
            </button>
          ))}
        </div>
      ) : (
        <p className="mt-1">{label} ordering isn&apos;t open right now.</p>
      )}
    </div>
  );
}
