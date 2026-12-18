"use client";
import React, { memo } from "react";
import { useTranslations } from "next-intl";

interface TotalDisplayProps {
  total: number;
}

const TotalDisplay = memo<TotalDisplayProps>(({ total }) => {
  const t = useTranslations("cart.lines");
  return (
    <div
      className="pt-3"
      style={{ borderTop: "1px solid var(--sidebar-border)" }}
    >
      <div className="flex justify-between text-lg font-semibold">
        <span style={{ color: "var(--foreground)" }}>
          {t("total")}
        </span>
        <span style={{ color: "var(--foreground)" }}>
          £{total.toFixed(2)}
        </span>
      </div>
    </div>
  );
});

TotalDisplay.displayName = "TotalDisplay";

export default TotalDisplay;
