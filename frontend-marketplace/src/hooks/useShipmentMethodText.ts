"use client";

import { useCallback } from "react";
import { useTranslations } from "next-intl";
import type { ShipmentMethodDisplay } from "@/lib/shipmentMethodDisplay";

/**
 * Short headline of a courier service in the visitor's language: "Tracked · 48h",
 * "Not tracked", or the courier's own wording when its name says nothing about tracking.
 */
export function useShipmentMethodText() {
  const t = useTranslations("shipping.method");
  return useCallback(
    (display: ShipmentMethodDisplay): string => {
      if (display.tracking === "untracked") return t("untracked");
      if (display.tracking === "tracked") {
        return display.speedHours
          ? t("trackedHours", { hours: display.speedHours })
          : t("tracked");
      }
      return display.headline;
    },
    [t]
  );
}
