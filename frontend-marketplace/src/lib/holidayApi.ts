import { getClientApiBaseUrl } from "@/config/api";
import { fetchWithTimeout } from "@/utils/fetchWithTimeout";

export type HolidayTheme = "christmas" | "new_year";

/** A holiday customers can order for (Christmas, New Year). Mirrors the API. */
export interface HolidayEvent {
  id: number;
  name: string;
  theme: HolidayTheme;
  emoji: string;
  label: string;
  /** Percent, as a decimal string (e.g. "15"). */
  surcharge_percent: string;
  delivery_window_label: string;
}

/** Holiday fields the cart API returns alongside the usual cart data. */
export interface CartHolidayFields {
  holiday_event?: HolidayEvent | null;
  holiday_event_open?: boolean;
  /** Basket lines the order type no longer allows (availability changed since adding). */
  unavailable_items?: UnavailableItem[];
  holiday_fee_percent?: string;
  holiday_fee_amount?: string;
  is_home_delivery?: boolean;
}

export const HOLIDAY_UNAVAILABLE_CODE = "holiday_unavailable";
/** A product can't be ordered for the basket's order type (HTTP 400). */
export const PRODUCT_UNAVAILABLE_CODE = "product_unavailable_for_order_type";
/** Checkout dropped switched-off products from the basket; review it again (HTTP 409). */
export const CART_ITEMS_REMOVED_CODE = "cart_items_removed";
/** Switching order type would drop products; confirm first (HTTP 409). */
export const UNAVAILABLE_ITEMS_CODE = "order_type_has_unavailable_items";

/** ``Product.available_for``: which order types may include the product. */
export type ProductAvailability =
  | "all"
  | "regular"
  | "christmas"
  | "new_year"
  | "christmas_new_year";

/** A basket line the order type does not allow (API ``unavailable_items``). */
export interface UnavailableItem {
  product_id: number;
  name: string;
  quantity?: string;
  available_for?: ProductAvailability;
}

const AVAILABILITY_THEMES: Record<ProductAvailability, readonly HolidayTheme[]> = {
  all: [],
  regular: [],
  christmas: ["christmas"],
  new_year: ["new_year"],
  christmas_new_year: ["christmas", "new_year"],
};

/**
 * Can a product with this availability be ordered for ``event`` (null = regular order)?
 * Mirrors the server rule, which stays the authority: used only to label and disable.
 * Products without the field (older cached payloads) count as available everywhere.
 */
export function productAvailableForOccasion(
  availableFor: ProductAvailability | string | null | undefined,
  event: Pick<HolidayEvent, "theme"> | null | undefined
): boolean {
  if (!availableFor || availableFor === "all") return true;
  if (availableFor === "regular") return !event;
  const themes = AVAILABILITY_THEMES[availableFor as ProductAvailability];
  if (!themes) return true;
  return event ? themes.includes(event.theme) : false;
}

/** Open events a product with this availability can be ordered for. */
export function eventsForProduct(
  availableFor: ProductAvailability | string | null | undefined,
  events: HolidayEvent[]
): HolidayEvent[] {
  return events.filter((e) => productAvailableForOccasion(availableFor, e));
}

/** "Christmas", "New Year", "Christmas & New Year"; null when available for every order. */
export function festiveAvailabilityLabel(
  availableFor: ProductAvailability | string | null | undefined
): string | null {
  switch (availableFor) {
    case "christmas":
      return "Christmas";
    case "new_year":
      return "New Year";
    case "christmas_new_year":
      return "Christmas & New Year";
    default:
      return null;
  }
}

/** Server message when a cart change was refused for order-type reasons, else null. */
export function orderTypeErrorMessage(error: unknown): string | null {
  const data = (error as { response?: { data?: unknown } })?.response?.data;
  if (!data || typeof data !== "object") return null;
  const { code, error: message } = data as { code?: unknown; error?: unknown };
  if (code === PRODUCT_UNAVAILABLE_CODE && typeof message === "string") return message;
  return null;
}

const EVENTS_FETCH_TIMEOUT_MS = 8_000;

/** Open holidays; [] on any failure so the storefront simply stays regular. */
export async function fetchHolidayEvents(): Promise<HolidayEvent[]> {
  try {
    const response = await fetchWithTimeout(
      `${getClientApiBaseUrl()}/api/holiday-events/`,
      {
        method: "GET",
        credentials: "omit",
        headers: { Accept: "application/json" },
      },
      EVENTS_FETCH_TIMEOUT_MS
    );
    if (!response.ok) return [];
    const data: unknown = await response.json();
    return Array.isArray(data) ? (data as HolidayEvent[]) : [];
  } catch {
    return [];
  }
}

const UNDECORATED_PATHS = ["/festival", "/festival-menu", "/admin", "/admin-panel"];

/**
 * Staff tools (till, festival menu, admin) never dress for a customer's order type:
 * they keep the plain palette so nothing about them shifts mid-service.
 */
export function isOccasionDecorated(pathname: string | null | undefined): boolean {
  if (!pathname) return true;
  return !UNDECORATED_PATHS.some((p) => pathname === p || pathname.startsWith(`${p}/`));
}

/** Christmas wins while it is on; otherwise New Year; otherwise no season. */
export function pickSeasonTheme(events: HolidayEvent[]): HolidayTheme | null {
  if (events.some((e) => e.theme === "christmas")) return "christmas";
  if (events.some((e) => e.theme === "new_year")) return "new_year";
  return null;
}

export function percentOf(event: HolidayEvent | null | undefined): number {
  const n = parseFloat(event?.surcharge_percent ?? "0");
  return Number.isFinite(n) && n > 0 ? n : 0;
}

/** Round pence half-to-even, like Python's Decimal rounding on the server. */
function roundPenceHalfEven(pence: number): number {
  const fixed = Math.round(pence * 1e6) / 1e6; // shed float noise (e.g. 449.99999)
  const floor = Math.floor(fixed);
  const diff = fixed - floor;
  if (Math.abs(diff - 0.5) < 1e-9) return floor % 2 === 0 ? floor : floor + 1;
  return Math.round(fixed);
}

/** Holiday rate on an items subtotal (same formula and rounding as the server). */
export function holidayFeeAmount(subtotal: number, percent: number): number {
  if (!(subtotal > 0) || !(percent > 0)) return 0;
  return roundPenceHalfEven(subtotal * percent) / 100;
}

/** Unit price with the holiday rate, rounded to pence. */
export function holidayUnitPrice(price: number, percent: number): number {
  return roundPenceHalfEven(price * (100 + percent)) / 100;
}

export function seasonGreeting(theme: HolidayTheme): string {
  return theme === "christmas" ? "Merry Christmas" : "Happy New Year";
}
