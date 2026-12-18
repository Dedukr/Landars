"use client";
import React, { memo } from "react";
import { useTranslations } from "next-intl";

interface DeliveryFeeDisplayProps {
  deliveryFee: number;
  isFree: boolean;
  reasoning?: string;
  hasSausages?: boolean;
  weight?: number;
  dependsOnCourier?: boolean;
  overweight?: boolean;
  /** When true, show "Enter address" instead of a fee (checkout before address). */
  addressPending?: boolean;
  /** Highlight free delivery in green (e.g. order over £200). */
  highlightFree?: boolean;
}

const DeliveryFeeDisplay = memo<DeliveryFeeDisplayProps>(({
  deliveryFee,
  isFree,
  reasoning,
  hasSausages,
  weight,
  dependsOnCourier,
  overweight,
  addressPending = false,
  highlightFree = false,
}) => {
  const t = useTranslations("cart.lines");
  const feeColor = highlightFree && isFree ? "var(--success-text)" : "var(--foreground)";

  return (
    <>
      <div className="flex justify-between text-sm">
        <span
          style={{ color: "var(--foreground)", opacity: 0.7 }}
        >
          {t("delivery")}
        </span>
        <span
          className="font-medium"
          style={{ color: feeColor }}
        >
          {addressPending ? (
            <span style={{ opacity: 0.7 }}>{t("enterAddress")}</span>
          ) : dependsOnCourier ? (
            <span style={{ opacity: 0.7 }}>{t("atCheckout")}</span>
          ) : isFree ? (
            t("free")
          ) : (
            `£${deliveryFee.toFixed(2)}`
          )}
        </span>
      </div>

      {/* Delivery Fee Breakdown */}
      {!addressPending && !dependsOnCourier && deliveryFee > 0 && (
        <div
          className="text-xs"
          style={{ color: "var(--foreground)", opacity: 0.6 }}
        >
          {reasoning}
          {hasSausages && (
            <span>
              {" "}
              • {t("weight", { weight: (weight ?? 0).toFixed(1) })}
            </span>
          )}
        </div>
      )}
      {(dependsOnCourier || overweight) && (
        <div
          className="text-xs"
          style={{ color: "var(--foreground)", opacity: 0.6 }}
        >
          {reasoning}
        </div>
      )}
    </>
  );
});

DeliveryFeeDisplay.displayName = "DeliveryFeeDisplay";

export default DeliveryFeeDisplay;
