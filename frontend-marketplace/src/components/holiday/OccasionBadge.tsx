import { useTranslations } from "next-intl";
import type { HolidayEvent } from "@/lib/holidayApi";

interface OccasionBadgeProps {
  event: Pick<HolidayEvent, "theme" | "label" | "name"> | null | undefined;
  size?: "sm" | "md";
  className?: string;
}

/** Gift-tag pill marking a Christmas / New Year order. Renders nothing for regular orders. */
export default function OccasionBadge({
  event,
  size = "sm",
  className = "",
}: OccasionBadgeProps) {
  const t = useTranslations("holiday");
  if (!event) return null;
  return (
    <span
      className={`season-tag season-tag--${event.theme} season-tag--${size} ${className}`.trim()}
      title={t("occasionOrder", { label: event.name })}
    >
      <span className="season-tag-hole" aria-hidden="true" />
      {t("occasionOrder", { label: event.label })}
    </span>
  );
}
