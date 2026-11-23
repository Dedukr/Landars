"use client";

import React from "react";
import { Snowflake, UtensilsCrossed } from "lucide-react";
import { cn } from "@/lib/utils";
import type { ProductVariantOption } from "@/components/product/types";

interface VariantSwitchProps {
  variants: ProductVariantOption[];
  selectedId: number;
  onSelect: (id: number) => void;
  size?: "sm" | "md";
  /** Show each version's price next to its label. */
  showPrices?: boolean;
  className?: string;
}

function formatPrice(price: string): string {
  const n = parseFloat(price);
  return Number.isFinite(n) ? `£${n.toFixed(2)}` : "";
}

/** Segmented "Ready to eat | Frozen" switch between versions of the same dish. */
export default function VariantSwitch({
  variants,
  selectedId,
  onSelect,
  size = "sm",
  showPrices = false,
  className,
}: VariantSwitchProps) {
  if (variants.length < 2) return null;

  return (
    <div
      role="group"
      aria-label="Choose frozen or ready to eat"
      className={cn(
        "inline-flex w-full rounded-lg border p-0.5 gap-0.5",
        className
      )}
      style={{ borderColor: "var(--sidebar-border)", background: "var(--sidebar-bg)" }}
    >
      {variants.map((variant) => {
        const selected = variant.id === selectedId;
        const Icon = variant.storage === "frozen" ? Snowflake : UtensilsCrossed;
        const price = showPrices ? formatPrice(variant.price) : "";
        return (
          <button
            key={variant.id}
            type="button"
            aria-pressed={selected}
            aria-label={`${variant.storage_label}${price ? `, ${price}` : ""}`}
            onClick={(e) => {
              e.preventDefault();
              e.stopPropagation();
              if (!selected) onSelect(variant.id);
            }}
            className={cn(
              "flex-1 min-w-0 inline-flex items-center justify-center gap-1 rounded-md font-semibold transition-colors outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]",
              size === "sm"
                ? "px-1 py-1 text-[10px] sm:text-xs min-h-[28px] sm:min-h-[32px]"
                : "px-3 py-2 text-sm min-h-[44px]"
            )}
            style={
              selected
                ? {
                    background: "var(--card-bg)",
                    color: "var(--foreground)",
                    boxShadow: "var(--card-shadow)",
                  }
                : { color: "var(--muted-foreground)" }
            }
          >
            <Icon
              className={size === "sm" ? "h-3 w-3 shrink-0" : "h-4 w-4 shrink-0"}
              aria-hidden
              strokeWidth={2.25}
            />
            <span className="truncate">
              {size === "sm"
                ? variant.storage === "frozen"
                  ? "Frozen"
                  : "Ready"
                : variant.storage_label}
            </span>
            {price ? <span className="tabular-nums opacity-80">· {price}</span> : null}
          </button>
        );
      })}
    </div>
  );
}
