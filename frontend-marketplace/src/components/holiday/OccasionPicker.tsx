"use client";

import { useEffect, useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { Truck, AlertTriangle, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { useSeason } from "@/contexts/SeasonContext";
import type { CartHolidayFields, HolidayEvent } from "@/lib/holidayApi";
import { FirBranch, Sparkles } from "./SeasonArt";

interface OccasionPickerProps {
  /** The basket's current occasion (from /api/cart/). */
  selected: HolidayEvent | null | undefined;
  /** False when the selected holiday has been switched off since. */
  selectedOpen?: boolean;
  /** Parcel (post) baskets can't be holiday orders. */
  isPost: boolean;
  /** Called with the fresh cart after a successful change. */
  onChanged?: (cart: CartHolidayFields) => void;
  compact?: boolean;
  /** Cards side by side on one short row (the shop), instead of stacked. */
  row?: boolean;
}

const BURST_FLAKES = 14;

/**
 * "When is this order for?" — Regular / 🎄 Christmas / 🎆 New Year.
 * Customers choose the occasion only; the delivery day is assigned by us.
 */
export default function OccasionPicker({
  selected,
  selectedOpen = true,
  isPost,
  onChanged,
  compact = false,
  row = false,
}: OccasionPickerProps) {
  const t = useTranslations("occasion");
  const { events, setOccasion } = useSeason();
  const [pendingId, setPendingId] = useState<number | null | undefined>(undefined);
  const [burst, setBurst] = useState<{ key: number; theme: string } | null>(null);

  useEffect(() => {
    if (!burst) return;
    const id = setTimeout(() => setBurst(null), 1400);
    return () => clearTimeout(id);
  }, [burst]);

  const selectedId = selected?.id ?? null;
  const selectedClosed = Boolean(selected) && !selectedOpen;

  // Nothing to choose and nothing to fix: stay out of the way.
  if (events.length === 0 && !selected) return null;

  async function choose(eventId: number | null) {
    if (eventId === selectedId || pendingId !== undefined) return;
    setPendingId(eventId);
    const result = await setOccasion(eventId);
    setPendingId(undefined);
    if (!result.ok) {
      // Cancelled = the customer chose to keep their current order type.
      if (!result.cancelled) toast.error(result.error);
      return;
    }
    const event = events.find((e) => e.id === eventId);
    if (event) setBurst({ key: Date.now(), theme: event.theme });
    onChanged?.(result.cart);
  }

  if (selectedClosed) {
    return (
      <div className="season-occasion-alert" role="alert">
        <AlertTriangle className="h-5 w-5 shrink-0" aria-hidden="true" />
        <div className="flex-1 min-w-0">
          <p className="font-semibold">
            {t("closedTitle", { event: selected?.name ?? "" })}
          </p>
          <p className="text-sm opacity-80">
            {t("closedText")}
          </p>
        </div>
        <button
          type="button"
          className="season-occasion-alert-btn"
          onClick={() => void choose(null)}
          disabled={pendingId !== undefined}
        >
          {t("switchToRegular")}
        </button>
      </div>
    );
  }

  return (
    <section
      id="order-type"
      className={`season-occasion${compact ? " season-occasion--compact" : ""}${row ? " season-occasion--row" : ""}`}
      aria-labelledby="season-occasion-title"
    >
      <div className="season-occasion-head">
        <h2 id="season-occasion-title" className="season-occasion-title">
          {t("title")}
        </h2>
        {!compact && (
          <p className="season-occasion-sub">
            {t("intro")}
          </p>
        )}
      </div>

      <div
        role="radiogroup"
        aria-labelledby="season-occasion-title"
        className="season-occasion-grid"
      >
        <OccasionCard
          checked={selectedId === null}
          pending={pendingId === null}
          onSelect={() => void choose(null)}
          className="season-card--regular"
          title={t("regularTitle")}
          note={t("regularNote")}
          art={<Truck className="season-card-icon" aria-hidden="true" />}
          compact={compact}
        />
        {events.map((event) => (
          <OccasionCard
            key={event.id}
            checked={selectedId === event.id}
            pending={pendingId === event.id}
            disabled={isPost}
            onSelect={() => void choose(event.id)}
            className={`season-card--${event.theme}`}
            title={event.label}
            note={event.delivery_window_label}
            rate={t("rate", { percent: event.surcharge_percent })}
            art={
              event.theme === "christmas" ? (
                <FirBranch className="season-card-art" />
              ) : (
                <Sparkles className="season-card-art" />
              )
            }
            compact={compact}
          />
        ))}
      </div>

      {isPost && events.length > 0 && (
        <p className="season-occasion-note">
          {t("postUnavailable")}
        </p>
      )}

      {burst && (
        <span
          key={burst.key}
          className={`season-burst season-burst--${burst.theme}`}
          aria-hidden="true"
        >
          {Array.from({ length: BURST_FLAKES }).map((_, i) => (
            <i
              key={i}
              style={{
                left: `${(i * 37) % 100}%`,
                animationDelay: `${(i % 5) * 0.06}s`,
              }}
            />
          ))}
        </span>
      )}
    </section>
  );
}

function OccasionCard({
  checked,
  pending,
  disabled = false,
  onSelect,
  className,
  title,
  note,
  rate,
  art,
  compact,
}: {
  checked: boolean;
  pending: boolean;
  disabled?: boolean;
  onSelect: () => void;
  className: string;
  title: string;
  note?: string;
  rate?: string;
  art: ReactNode;
  compact: boolean;
}) {
  const t = useTranslations("occasion");
  return (
    <button
      type="button"
      role="radio"
      aria-checked={checked}
      aria-label={[title, note, rate].filter(Boolean).join(", ")}
      disabled={disabled}
      onClick={onSelect}
      className={`season-card ${className}${checked ? " is-checked" : ""}`}
    >
      {!compact && <span className="season-card-art-wrap">{art}</span>}
      <span className="season-card-body">
        <span className="season-card-title">
          {title}
          {pending && (
            <Loader2 className="h-4 w-4 animate-spin" aria-label={t("updating")} />
          )}
        </span>
        {note && <span className="season-card-note">{note}</span>}
        {rate && <span className="season-card-rate">{rate}</span>}
      </span>
      <span className="season-card-check" aria-hidden="true" />
    </button>
  );
}
