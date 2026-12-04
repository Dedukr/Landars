import { festiveAvailabilityLabel } from "@/lib/holidayApi";

interface FestiveBadgeProps {
  availableFor: string | null | undefined;
  className?: string;
}

/** Order-type symbols, the same ones the order-type picker and banners use. */
export function festiveSymbols(availableFor: string | null | undefined): string[] {
  switch (availableFor) {
    case "christmas":
      return ["🎄"];
    case "new_year":
      return ["🎆"];
    case "christmas_new_year":
      return ["🎄", "🎆"];
    default:
      return [];
  }
}

/**
 * Corner mark for the product photo: 🎄 for Christmas-only, 🎆 for New Year-only, both
 * for products sold for either. Ordinary products (available for every order) get nothing.
 */
export default function FestiveBadge({ availableFor, className = "" }: FestiveBadgeProps) {
  const symbols = festiveSymbols(availableFor);
  const label = festiveAvailabilityLabel(availableFor);
  if (symbols.length === 0 || !label) return null;
  return (
    <span
      role="img"
      aria-label={`Available for ${label} orders only`}
      title={`Available for ${label} orders only`}
      data-testid="festive-badge"
      className={`inline-flex items-center justify-center gap-0.5 rounded-full border px-1.5 py-1 text-sm leading-none shadow-sm backdrop-blur-sm sm:px-2 sm:py-1.5 sm:text-base ${className}`.trim()}
      style={{
        background: "color-mix(in srgb, var(--card-bg) 88%, transparent)",
        borderColor: "var(--sidebar-border)",
      }}
    >
      {symbols.map((symbol) => (
        <span key={symbol} aria-hidden="true">
          {symbol}
        </span>
      ))}
    </span>
  );
}
