"use client";
import React, { memo } from "react";
import { useTranslations } from "next-intl";

interface SubtotalDisplayProps {
  subtotal: number;
}

const SubtotalDisplay = memo<SubtotalDisplayProps>(({ subtotal }) => {
  const t = useTranslations("cart.lines");
  return (
    <div className="flex justify-between text-sm">
      <span
        style={{ color: "var(--foreground)", opacity: 0.7 }}
      >
        {t("subtotal")}
      </span>
      <span
        className="font-medium"
        style={{ color: "var(--foreground)" }}
      >
        £{subtotal.toFixed(2)}
      </span>
    </div>
  );
});

SubtotalDisplay.displayName = "SubtotalDisplay";

export default SubtotalDisplay;
