"use client";
import React, { memo } from "react";
import { useTranslations } from "next-intl";

interface DiscountDisplayProps {
  discount: number;
}

const DiscountDisplay = memo<DiscountDisplayProps>(({ discount }) => {
  const t = useTranslations("cart.lines");
  if (discount <= 0) return null;

  return (
    <div
      className="flex justify-between text-sm"
      style={{ color: "var(--success)" }}
    >
      <span>{t("discount")}</span>
      <span>-£{discount.toFixed(2)}</span>
    </div>
  );
});

DiscountDisplay.displayName = "DiscountDisplay";

export default DiscountDisplay;
