"use client";

import { useState } from "react";
import { useRouter } from "@/i18n/navigation";
import { ChevronRight, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { useTranslations } from "next-intl";
import { useAuth } from "@/contexts/AuthContext";
import { useSeason } from "@/contexts/SeasonContext";
import type { HolidayEvent } from "@/lib/holidayApi";
import { FirBranch, HollySprig, Sparkles } from "./SeasonArt";

/** "Christmas", "Christmas & New Year", "Christmas, New Year & …" (the last joint is translated). */
function joinNames(
  events: HolidayEvent[],
  joinLast: (rest: string, last: string) => string
): string {
  // Non-breaking spaces keep "New Year" together when the title wraps.
  const names = events.map((e) => e.name.replace(/ /g, "\u00a0"));
  if (names.length <= 1) return names.join("");
  return joinLast(names.slice(0, -1).join(", "), names[names.length - 1]);
}

/**
 * Foil-framed panel on the home hero listing every open holiday
 * ("Christmas & New Year orders are open") with one button per holiday.
 */
export default function HolidayHeroBanner({ className = "" }: { className?: string }) {
  const t = useTranslations("holiday.hero");
  const router = useRouter();
  const { user } = useAuth();
  const { events, theme, occasion, setOccasion, rememberIntent } = useSeason();
  const [busyId, setBusyId] = useState<number | null>(null);

  if (events.length === 0 || !theme) return null;

  const hasChristmas = events.some((e) => e.theme === "christmas");
  const rates = new Set(events.map((e) => e.surcharge_percent));
  const sharedRate = rates.size === 1 ? events[0].surcharge_percent : null;

  async function start(event: HolidayEvent) {
    if (busyId !== null) return;
    if (!user) {
      rememberIntent(event.id);
      toast.success(t("guestToast", { event: event.name }));
      router.push("/shop");
      return;
    }
    if (occasion?.id !== event.id) {
      setBusyId(event.id);
      const result = await setOccasion(event.id);
      setBusyId(null);
      if (!result.ok) {
        if (!result.cancelled) toast.error(result.error);
        return;
      }
      toast.success(t("basketSet", { label: event.label }));
    }
    router.push("/shop");
  }

  return (
    <div
      className={`season-hero-ribbon season-hero-ribbon--${theme} ${className}`.trim()}
    >
      {["tl", "tr", "bl", "br"].map((corner) => (
        <span
          key={corner}
          className={`season-hero-ribbon-corner season-hero-ribbon-corner--${corner}`}
          aria-hidden="true"
        />
      ))}
      <span className="season-hero-ribbon-art" aria-hidden="true">
        {hasChristmas ? <FirBranch /> : <Sparkles />}
      </span>
      <div className="season-hero-ribbon-text">
        <p className="season-hero-ribbon-title">
          {t("open", {
            names: joinNames(events, (rest, last) => t("joinLast", { rest, last })),
          })}
        </p>
        <ul className="season-hero-ribbon-windows">
          {events.map((event) => (
            <li key={event.id}>
              <span aria-hidden="true">{event.emoji}</span>{" "}
              <span className="font-semibold">{event.name}</span>
              {event.delivery_window_label
                ? ` · ${event.delivery_window_label}`
                : ""}
              {sharedRate === null ? ` · +${event.surcharge_percent}%` : ""}
            </li>
          ))}
        </ul>
        {sharedRate !== null && (
          <p className="season-hero-ribbon-sub">
            {t("rate", { percent: String(sharedRate) })}
          </p>
        )}
      </div>
      <div className="season-hero-ribbon-actions">
        {events.map((event) => {
          const alreadySet = occasion?.id === event.id;
          return (
            <button
              key={event.id}
              type="button"
              onClick={() => void start(event)}
              className="season-hero-ribbon-cta"
              disabled={busyId !== null}
            >
              {busyId === event.id ? (
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : event.theme === "christmas" ? (
                <HollySprig className="h-4 w-5" />
              ) : (
                <span aria-hidden="true">✦</span>
              )}
              {alreadySet
                ? t("shopYour", { event: event.name })
                : t("orderFor", { event: event.name })}
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            </button>
          );
        })}
      </div>
    </div>
  );
}
