/**
 * Parse Sendcloud / Royal Mail-style method names for UI (tracked vs not, 24h vs 48h).
 */

export type ShipmentMethodDisplay = {
  /** Whether the service is tracked; ``null`` when the name does not say. */
  tracking: "tracked" | "untracked" | null;
  /** Delivery promise of a tracked service ("24" / "48" hours), when named. */
  speedHours: "24" | "48" | null;
  /**
   * The courier's own wording, cleaned, for names that say nothing about tracking.
   * The UI words tracked / untracked services itself (``useShipmentMethodText``).
   */
  headline: string;
  /** Parcel tier / remainder, in the courier's words (e.g. "Medium Parcel 0-5kg"). */
  subtitle: string;
};

function tidyDetail(s: string): string {
  return s
    .replace(/\s+/g, " ")
    .replace(/^[\s\-–—]+|[\s\-–—]+$/g, "")
    .trim();
}

/**
 * Derive a short headline (tracked + service hours) and a subtitle (parcel type / band).
 */
export function parseShipmentMethodName(serviceName: string): ShipmentMethodDisplay {
  const raw = (serviceName || "").trim();
  if (!raw) {
    return { tracking: null, speedHours: null, headline: "", subtitle: "" };
  }

  if (/\b(untracked|non[-\s]?tracked)\b/i.test(raw)) {
    let sub = raw
      .replace(/Royal Mail/gi, "")
      .replace(/\b(untracked|non[-\s]?tracked)\b/gi, "")
      .replace(/\s+/g, " ");
    sub = tidyDetail(sub);
    return { tracking: "untracked", speedHours: null, headline: "", subtitle: sub };
  }

  let speed: "48" | "24" | null = null;
  if (/\btracked\s*48\b/i.test(raw)) {
    speed = "48";
  } else if (/\btracked\s*24\b/i.test(raw)) {
    speed = "24";
  }

  const tracked = Boolean(speed) || /\btracked\b/i.test(raw);
  const headline = tracked
    ? ""
    : tidyDetail(raw.replace(/^Royal Mail\s+/i, "")) || raw;

  let subtitle = raw
    .replace(/Royal Mail/gi, "")
    .replace(/Tracked\s*48/gi, "")
    .replace(/Tracked\s*24/gi, "")
    .replace(/\btracked\b/gi, "");
  subtitle = tidyDetail(subtitle);

  return {
    tracking: tracked ? "tracked" : null,
    speedHours: speed,
    headline,
    subtitle,
  };
}
