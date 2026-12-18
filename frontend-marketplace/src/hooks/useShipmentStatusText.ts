"use client";

import { useCallback } from "react";
import { useTranslations } from "next-intl";

/** Codes the backend sends in `shipment_status_code` (see shipping/carrier_status.py). */
const KNOWN_CODES = new Set([
  "pending_shipment",
  "label_created",
  "in_transit",
  "out_for_delivery",
  "delivered",
  "shipment_failed",
]);

/**
 * The carrier status in the visitor's language. The carrier's own text is English, so
 * it is shown only when the backend could not map it to a known code.
 */
export function useShipmentStatusText() {
  const t = useTranslations("shipping.status");
  return useCallback(
    (code: string | null | undefined, carrierText: string | null | undefined): string | null => {
      if (code && KNOWN_CODES.has(code)) return t(code);
      const raw = carrierText?.trim();
      return raw || null;
    },
    [t]
  );
}
