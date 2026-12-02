"use client";

import type { CSSProperties } from "react";
import { useSeason } from "@/contexts/SeasonContext";

/**
 * One mote of warm snow / champagne spark. ``x`` is a position in vw, so the inner
 * ones hug the page edge on every screen and the ``wide`` ones only show on screens with
 * real gutters. Fixed numbers (no randomness) keep the markup identical on every render.
 */
interface Mote {
  x: number;
  s: number; // px
  d: number; // s
  w: number; // s, negative = already in flight when the layer appears
  dx: number; // px drift
  o: number;
  wide?: boolean;
}

const MOTES: Mote[] = [
  { x: 0.4, s: 5, d: 27, w: -4, dx: 14, o: 0.85 },
  { x: 1.4, s: 3, d: 21, w: -13, dx: -10, o: 0.7 },
  { x: 2.3, s: 6, d: 33, w: -22, dx: 16, o: 0.75 },
  { x: 0.9, s: 4, d: 24, w: -9, dx: -12, o: 0.8 },
  { x: 99.5, s: 4, d: 25, w: -7, dx: -14, o: 0.8 },
  { x: 98.4, s: 6, d: 31, w: -18, dx: 11, o: 0.75 },
  { x: 97.6, s: 3, d: 22, w: -2, dx: -9, o: 0.7 },
  { x: 99.0, s: 5, d: 28, w: -15, dx: 13, o: 0.85 },
  { x: 4.2, s: 4, d: 30, w: -11, dx: 20, o: 0.6, wide: true },
  { x: 6.6, s: 6, d: 36, w: -26, dx: -18, o: 0.55, wide: true },
  { x: 8.4, s: 3, d: 24, w: -6, dx: 14, o: 0.6, wide: true },
  { x: 95.4, s: 5, d: 32, w: -20, dx: -16, o: 0.6, wide: true },
  { x: 93.2, s: 3, d: 26, w: -3, dx: 18, o: 0.55, wide: true },
  { x: 91.6, s: 6, d: 35, w: -14, dx: -20, o: 0.55, wide: true },
];

/**
 * The room around the page while an order type is chosen: candlelight in the corners,
 * strings of lights down both edges, a few motes drifting past the margins, and one
 * band of light that crosses the page at the moment the customer makes their choice.
 * Purely decorative: aria-hidden, no pointer events, absent for a regular order.
 */
export default function SeasonAtmosphere() {
  const { occasionTheme, occasionShift, snowEnabled } = useSeason();
  if (!occasionTheme) return null;

  return (
    <div
      className={`occ-atmosphere occ-atmosphere--${occasionTheme}`}
      data-motes={snowEnabled ? "on" : "off"}
      aria-hidden="true"
    >
      <div className="occ-glow" />
      <div className="occ-strand occ-strand--l">
        <i />
      </div>
      <div className="occ-strand occ-strand--r">
        <i />
      </div>
      {MOTES.map((m, i) => (
        <span
          key={i}
          className={`occ-mote${m.wide ? " occ-mote--wide" : ""}`}
          style={
            {
              "--x": m.x,
              "--s": `${m.s}px`,
              "--d": `${m.d}s`,
              "--w": `${m.w}s`,
              "--dx": `${m.dx}px`,
              "--o": m.o,
            } as CSSProperties
          }
        />
      ))}
      {occasionShift > 0 && <div key={occasionShift} className="occ-shift" />}
    </div>
  );
}
