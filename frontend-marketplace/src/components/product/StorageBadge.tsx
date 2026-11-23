import React from "react";
import { Snowflake, UtensilsCrossed } from "lucide-react";
import { cn } from "@/lib/utils";

interface StorageBadgeProps {
  storage?: string | null;
  label?: string | null;
  size?: "sm" | "md";
  className?: string;
}

/** "Frozen" / "Ready to eat" pill. Renders nothing for unknown values. */
export default function StorageBadge({
  storage,
  label,
  size = "sm",
  className,
}: StorageBadgeProps) {
  if (storage !== "frozen" && storage !== "ready") return null;
  const frozen = storage === "frozen";
  const Icon = frozen ? Snowflake : UtensilsCrossed;
  const text = label?.trim() || (frozen ? "Frozen" : "Ready to eat");

  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border font-semibold whitespace-nowrap",
        size === "sm" ? "px-2 py-0.5 text-[10px] sm:text-[11px]" : "px-2.5 py-1 text-xs",
        className
      )}
      style={
        frozen
          ? {
              background: "var(--info-bg)",
              color: "var(--info-text)",
              borderColor: "var(--info-border)",
            }
          : {
              background: "var(--success-bg)",
              color: "var(--success-text)",
              borderColor: "var(--success-border)",
            }
      }
    >
      <Icon className={size === "sm" ? "h-3 w-3" : "h-3.5 w-3.5"} aria-hidden strokeWidth={2.25} />
      {text}
    </span>
  );
}
