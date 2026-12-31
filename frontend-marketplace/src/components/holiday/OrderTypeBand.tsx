"use client";

import { useTranslations } from "next-intl";
import { Link, usePathname } from "@/i18n/navigation";
import { useSeason } from "@/contexts/SeasonContext";
import { percentOf } from "@/lib/holidayApi";
import { FirBranch, GiftBow, Glint, Sparkles } from "./SeasonArt";

/** The picker lives on these pages already, right where the order is built. */
const PICKER_PAGES = ["/shop", "/cart", "/checkout"];

/**
 * A slim, stitched band under the header that says which order you are building
 * ("Christmas order · Delivered 23–25 December · +15% holiday rate") with a way back to
 * the picker. Shown on every customer page while a festive order type is chosen.
 */
export default function OrderTypeBand() {
  const t = useTranslations("holiday.band");
  const tOccasion = useTranslations("occasion");
  const pathname = usePathname();
  const { occasion, occasionTheme } = useSeason();
  if (!occasion || !occasionTheme) return null;
  if (PICKER_PAGES.some((p) => pathname === p || pathname?.startsWith(`${p}/`))) return null;

  const percent = percentOf(occasion);
  const Art = occasionTheme === "christmas" ? FirBranch : Sparkles;

  return (
    <aside
      className={`occ-band occ-band--${occasionTheme}`}
      aria-label={t("label", { event: occasion.name })}
    >
      <Art className="occ-band-art occ-band-art--l" />
      <div className="occ-band-inner">
        {occasionTheme === "christmas" ? (
          <GiftBow className="occ-band-icon" />
        ) : (
          <Glint className="occ-band-icon" />
        )}
        <span className="occ-band-name">{t("order", { event: occasion.name })}</span>
        {occasion.delivery_window_label && (
          <span className="occ-band-part">
            <i className="occ-band-sep" aria-hidden="true" />
            <span className="occ-band-meta">{occasion.delivery_window_label}</span>
          </span>
        )}
        {percent > 0 && (
          <span className="occ-band-part">
            <i className="occ-band-sep" aria-hidden="true" />
            <span className="occ-band-meta">
              {tOccasion("rate", { percent: String(percent) })}
            </span>
          </span>
        )}
        <Link href="/shop/#order-type" className="occ-band-change">
          {t("change")}
        </Link>
      </div>
      <Art className="occ-band-art occ-band-art--r" />
    </aside>
  );
}
