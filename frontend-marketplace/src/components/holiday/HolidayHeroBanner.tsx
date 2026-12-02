"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { ChevronRight, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { useAuth } from "@/contexts/AuthContext";
import { useSeason } from "@/contexts/SeasonContext";
import type { HolidayEvent } from "@/lib/holidayApi";
import { FirBranch, HollySprig, Sparkles } from "./SeasonArt";

/** "Christmas", "Christmas & New Year", "Christmas, New Year & …" */
function joinNames(events: HolidayEvent[]): string {
  // Non-breaking spaces keep "New Year" together when the title wraps.
  const names = events.map((e) => e.name.replace(/ /g, "\u00a0"));
  if (names.length <= 1) return names.join("");
  return `${names.slice(0, -1).join(", ")} & ${names[names.length - 1]}`;
}

/**
 * Foil-framed panel on the home hero listing every open holiday
 * ("Christmas & New Year orders are open") with one button per holiday.
 */
export default function HolidayHeroBanner({ className = "" }: { className?: string }) {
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
      toast.success(
        `Showing ${event.name} orders. We'll set your basket to ${event.name} when you sign in.`
      );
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
      toast.success(`Your basket is set to ${event.label}.`);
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
          {joinNames(events)} orders are open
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
          <p className="season-hero-ribbon-sub">Holiday rate +{sharedRate}%</p>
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
                ? `Shop your ${event.name} order`
                : `Order for ${event.name}`}
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            </button>
          );
        })}
      </div>
    </div>
  );
}
