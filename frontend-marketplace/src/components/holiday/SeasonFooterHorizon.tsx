"use client";

import { useTranslations } from "next-intl";
import { useSeason } from "@/contexts/SeasonContext";
import { Ornament, WinterHorizon } from "./SeasonArt";

/** Paper-cut winter valley above the footer, with the season's greeting (season only). */
export default function SeasonFooterHorizon() {
  const t = useTranslations("holiday.greeting");
  const { theme } = useSeason();
  if (!theme) return null;
  return (
    <div className={`season-horizon season-horizon--${theme}`}>
      <WinterHorizon className="season-horizon-art" />
      <p className="season-greeting">
        <Ornament className="season-greeting-rule" />
        {t(theme)}
        <Ornament className="season-greeting-rule" />
      </p>
    </div>
  );
}
