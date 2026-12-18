import { useTranslations } from "next-intl";
import {
  festiveAvailabilityKey,
  type ProductAvailability,
} from "@/lib/holidayApi";

interface FestiveTagProps {
  availableFor: ProductAvailability | string | null | undefined;
  className?: string;
}

/**
 * Quiet label on a product that can only be ordered for Christmas and / or New Year
 * ("🎄 Christmas", "Christmas & New Year"). Renders nothing for ordinary products.
 */
export default function FestiveTag({ availableFor, className = "" }: FestiveTagProps) {
  const t = useTranslations("holiday");
  const key = festiveAvailabilityKey(availableFor);
  if (!key) return null;
  const label = t(`availability.${key}`);
  const emoji =
    availableFor === "new_year" ? "🎆" : availableFor === "christmas" ? "🎄" : "🎄";
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${className}`.trim()}
      style={{
        background: "var(--sidebar-bg)",
        borderColor: "var(--sidebar-border)",
        color: "var(--muted-foreground)",
      }}
      title={t(`availableOnly.${key}`)}
    >
      <span aria-hidden="true">{emoji}</span>
      {label}
    </span>
  );
}
