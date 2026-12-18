"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useTranslations } from "next-intl";
import { usePathname } from "@/i18n/navigation";
import { useAuth } from "@/contexts/AuthContext";
import { useCart } from "@/contexts/CartContext";
import { httpClient, type HttpError } from "@/utils/httpClient";
import { getPersistedUserId } from "@/utils/persistedUser";
import OccasionSwitchDialog from "@/components/holiday/OccasionSwitchDialog";
import {
  fetchHolidayEvents,
  isOccasionDecorated,
  pickSeasonTheme,
  UNAVAILABLE_ITEMS_CODE,
  type CartHolidayFields,
  type HolidayEvent,
  type HolidayTheme,
  type UnavailableItem,
} from "@/lib/holidayApi";

/** A guest's chosen order type; applied to their basket when they sign in. */
const INTENT_KEY = "landars_holiday_intent";
/** The order type the signed-in basket had last time, so a page load starts on the right catalogue. */
const BASKET_HINT_KEY = "landars_holiday_basket";
const SNOW_OFF_KEY = "landars_season_snow_off";

/**
 * Development-only preview: open any page with ?season=christmas or
 * ?season=new_year to see the decorations while no holiday is switched on in
 * the admin. Compiled out of production builds (NODE_ENV is inlined).
 */
function devPreviewEvents(): HolidayEvent[] | null {
  if (process.env.NODE_ENV === "production") return null;
  const asked =
    new URLSearchParams(window.location.search).get("season") ??
    window.sessionStorage.getItem("landars_season_preview");
  if (asked !== "christmas" && asked !== "new_year") return null;
  window.sessionStorage.setItem("landars_season_preview", asked);
  const christmas = asked === "christmas";
  return [
    {
      id: -1,
      name: christmas ? "Christmas" : "New Year",
      theme: asked,
      emoji: christmas ? "🎄" : "🎆",
      label: christmas ? "Christmas" : "New Year",
      surcharge_percent: "15",
      delivery_window_label: christmas
        ? "Delivered 22–24 December"
        : "Delivered 29–31 December",
    },
  ];
}

function readStorage(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStorage(key: string, value: string | null): void {
  try {
    if (value === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, value);
  } catch {
    /* private mode / blocked storage — decoration prefs are optional */
  }
}

export type OccasionResult =
  | { ok: true; cart: CartHolidayFields }
  /** ``cancelled``: the customer chose to keep their current order type. */
  | { ok: false; error: string; cancelled?: boolean };

/** Lines the server refused to drop silently when the order type changes (HTTP 409). */
function unavailableItemsFrom(error: unknown): UnavailableItem[] | null {
  const response = (error as HttpError)?.response;
  const data = response?.data as
    | { code?: unknown; unavailable_items?: unknown }
    | undefined;
  if (
    response?.status === 409 &&
    data?.code === UNAVAILABLE_ITEMS_CODE &&
    Array.isArray(data.unavailable_items)
  ) {
    return data.unavailable_items as UnavailableItem[];
  }
  return null;
}

interface SeasonContextValue {
  /** Holidays open for ordering right now. */
  events: HolidayEvent[];
  /** Site decoration theme (null = regular look). */
  theme: HolidayTheme | null;
  /** Holiday the signed-in customer's basket is set to (null = regular). */
  cartOccasion: HolidayEvent | null;
  /**
   * The order type the customer is shopping for: their basket's (signed in) or their
   * saved choice (guest). Null = a regular order, or an event that is no longer open.
   * Drives which products the catalogue lists.
   */
  occasion: HolidayEvent | null;
  /** False until the basket's order type is known (auth + basket read). */
  occasionReady: boolean;
  /**
   * Theme of the selected order type while the interface is dressed for it (null for a
   * regular order and on staff pages). Mirrors ``<html data-occasion>``.
   */
  occasionTheme: HolidayTheme | null;
  /** Bumps each time the customer picks a festive order type: the one-off "season shift". */
  occasionShift: number;
  /** True when the basket ships by post (holiday orders unavailable). */
  cartIsPost: boolean;
  /** Push fresh cart data into the context (pages that fetch /api/cart/ call this). */
  syncFromCart: (cart: CartHolidayFields | null | undefined) => void;
  /**
   * Choose the order type. Signed in: set on the basket (the server asks before dropping
   * products that don't fit, see {@link OccasionSwitchDialog}). Guests: remembered, and
   * applied to their basket when they sign in.
   */
  setOccasion: (eventId: number | null) => Promise<OccasionResult>;
  /** Guests: remember a holiday choice to apply once they sign in (null clears it). */
  rememberIntent: (eventId: number | null) => void;
  snowEnabled: boolean;
  setSnowEnabled: (on: boolean) => void;
}

const SeasonContext = createContext<SeasonContextValue | null>(null);

function errorMessage(error: unknown, fallback: string): string {
  const data = (error as HttpError)?.response?.data;
  if (data && typeof data === "object" && "error" in data) {
    return String((data as { error: unknown }).error);
  }
  return fallback;
}

interface PendingSwitch {
  /** Holiday being switched to, or ``null`` for a regular order. */
  eventName: string | null;
  items: UnavailableItem[];
}

function storedId(key: string): number | null {
  const id = Number(readStorage(key));
  return Number.isFinite(id) && id > 0 ? id : null;
}

export function SeasonProvider({ children }: { children: ReactNode }) {
  const t = useTranslations("occasion");
  const { user, loading: authLoading } = useAuth();
  const { cart, reloadCart } = useCart();
  const [events, setEvents] = useState<HolidayEvent[]>([]);
  const [cartOccasion, setCartOccasion] = useState<HolidayEvent | null>(null);
  const [cartSynced, setCartSynced] = useState(false);
  const [guestEventId, setGuestEventId] = useState<number | null>(null);
  const [basketHintId, setBasketHintId] = useState<number | null>(null);
  const [pendingSwitch, setPendingSwitch] = useState<PendingSwitch | null>(null);
  const [cartIsPost, setCartIsPost] = useState(false);
  const [snowEnabled, setSnowEnabledState] = useState(true);
  const intentAppliedRef = useRef(false);
  const settleSwitchRef = useRef<((remove: boolean) => void) | null>(null);
  // Read inside stable callbacks, so they never change identity (and re-run effects).
  const latestRef = useRef({ user, events, reloadCart });
  latestRef.current = { user, events, reloadCart };

  const [occasionShift, setOccasionShift] = useState(0);
  const pathname = usePathname();
  const decorated = isOccasionDecorated(pathname);

  // Which order type the catalogue lists for. Before the basket is read, a returning
  // customer keeps the order type their basket had last time (no flash of the wrong range).
  const occasionId = useMemo(() => {
    if (user) return cartSynced ? (cartOccasion?.id ?? null) : basketHintId;
    if (authLoading && getPersistedUserId() !== null) return basketHintId;
    return guestEventId;
  }, [user, authLoading, cartSynced, cartOccasion, basketHintId, guestEventId]);
  const occasion = useMemo(
    () => events.find((e) => e.id === occasionId) ?? null,
    [events, occasionId]
  );
  const occasionReady = !authLoading && (!user || cartSynced);

  // The interface is dressed for the order type the customer chose; with a regular order
  // it keeps the ambient look of whichever holiday is open (an invitation to order).
  const occasionTheme = decorated ? (occasion?.theme ?? null) : null;
  const theme = useMemo(
    () => occasion?.theme ?? pickSeasonTheme(events),
    [occasion, events]
  );

  useEffect(() => {
    let cancelled = false;
    let preview: HolidayEvent[] | null = null;
    try {
      preview = devPreviewEvents();
    } catch {
      /* storage blocked — preview is optional */
    }
    if (preview) setEvents(preview);
    else
      void fetchHolidayEvents().then((list) => {
        if (!cancelled) setEvents(list);
      });
    setSnowEnabledState(readStorage(SNOW_OFF_KEY) !== "1");
    setGuestEventId(storedId(INTENT_KEY));
    setBasketHintId(storedId(BASKET_HINT_KEY));
    return () => {
      cancelled = true;
    };
  }, []);

  // Scope every seasonal style to <html data-season="…">.
  useEffect(() => {
    const root = document.documentElement;
    if (theme) root.dataset.season = theme;
    else delete root.dataset.season;
    return () => {
      delete root.dataset.season;
    };
  }, [theme]);

  // …and the order-type layer (palette, atmosphere, trims) to <html data-occasion="…">.
  useEffect(() => {
    const root = document.documentElement;
    if (occasionTheme) root.dataset.occasion = occasionTheme;
    else delete root.dataset.occasion;
    return () => {
      delete root.dataset.occasion;
    };
  }, [occasionTheme]);

  const syncFromCart = useCallback(
    (cart: CartHolidayFields | null | undefined) => {
      if (!cart) return;
      const occasionId = cart.holiday_event?.id ?? null;
      setCartOccasion(cart.holiday_event ?? null);
      setCartIsPost(cart.is_home_delivery === false);
      setCartSynced(true);
      setBasketHintId(occasionId);
      writeStorage(BASKET_HINT_KEY, occasionId === null ? null : String(occasionId));
    },
    []
  );

  const rememberIntent = useCallback((eventId: number | null) => {
    writeStorage(INTENT_KEY, eventId === null ? null : String(eventId));
    setGuestEventId(eventId);
  }, []);

  /** Resolves true when the customer agrees to drop the listed lines, false to keep things. */
  const askToRemove = useCallback(
    (eventId: number | null, items: UnavailableItem[]) =>
      new Promise<boolean>((resolve) => {
        settleSwitchRef.current?.(false);
        settleSwitchRef.current = resolve;
        const eventName =
          eventId === null
            ? null
            : (latestRef.current.events.find((e) => e.id === eventId)?.name ?? null);
        setPendingSwitch({ eventName, items });
      }),
    []
  );

  const settleSwitch = useCallback((remove: boolean) => {
    settleSwitchRef.current?.(remove);
    settleSwitchRef.current = null;
    setPendingSwitch(null);
  }, []);

  const setOccasion = useCallback(
    async (eventId: number | null): Promise<OccasionResult> => {
      if (!latestRef.current.user) {
        // A guest has no basket yet: the choice shapes the catalogue and is applied at sign-in.
        rememberIntent(eventId);
        const event = latestRef.current.events.find((e) => e.id === eventId) ?? null;
        if (event) setOccasionShift((n) => n + 1);
        return { ok: true, cart: { holiday_event: event } };
      }
      const put = (removeUnavailable: boolean) =>
        httpClient.put<CartHolidayFields>("/api/cart/", {
          holiday_event: eventId,
          ...(removeUnavailable ? { remove_unavailable: true } : {}),
        });
      try {
        let cart: CartHolidayFields;
        try {
          cart = await put(false);
        } catch (error) {
          const clash = unavailableItemsFrom(error);
          if (!clash) throw error;
          // Never silent: the customer sees what would go, and may keep their order type.
          if (!(await askToRemove(eventId, clash))) {
            return { ok: false, error: "", cancelled: true };
          }
          cart = await put(true);
          await latestRef.current.reloadCart();
        }
        syncFromCart(cart);
        if (cart.holiday_event) setOccasionShift((n) => n + 1);
        return { ok: true, cart };
      } catch (error) {
        return { ok: false, error: errorMessage(error, t("updateFailed")) };
      }
    },
    [syncFromCart, rememberIntent, askToRemove, t]
  );

  // Signed-in: read the basket's occasion once, then apply a guest's saved intent.
  useEffect(() => {
    if (!user) {
      setCartOccasion(null);
      setCartIsPost(false);
      setCartSynced(false);
      intentAppliedRef.current = false;
      return;
    }
    let cancelled = false;
    void (async () => {
      let cart: CartHolidayFields | null = null;
      try {
        cart = await httpClient.get<CartHolidayFields>("/api/cart/");
      } catch {
        return;
      }
      if (cancelled) return;
      syncFromCart(cart);

      const intent = readStorage(INTENT_KEY);
      if (!intent || intentAppliedRef.current) return;
      intentAppliedRef.current = true;
      rememberIntent(null);
      const id = Number(intent);
      if (Number.isFinite(id) && cart?.is_home_delivery !== false) {
        await setOccasion(id);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [user, syncFromCart, setOccasion, rememberIntent]);

  // Basket lines changed: the server may have dropped the occasion (parcel-only
  // basket), so re-read it while a holiday is selected.
  const cartLinesKey = useMemo(
    () =>
      cart
        .map((item) => `${item.productId}:${item.quantity}`)
        .sort()
        .join(","),
    [cart]
  );
  const occasionSetRef = useRef(false);
  occasionSetRef.current = cartOccasion !== null;
  useEffect(() => {
    if (!user || !occasionSetRef.current) return;
    const timeoutId = setTimeout(() => {
      void httpClient
        .get<CartHolidayFields>("/api/cart/")
        .then(syncFromCart)
        .catch(() => {});
    }, 900);
    return () => clearTimeout(timeoutId);
  }, [cartLinesKey, user, syncFromCart]);

  const setSnowEnabled = useCallback((on: boolean) => {
    setSnowEnabledState(on);
    writeStorage(SNOW_OFF_KEY, on ? null : "1");
  }, []);

  const value = useMemo<SeasonContextValue>(
    () => ({
      events,
      theme,
      cartOccasion,
      occasion,
      occasionReady,
      occasionTheme,
      occasionShift,
      cartIsPost,
      syncFromCart,
      setOccasion,
      rememberIntent,
      snowEnabled,
      setSnowEnabled,
    }),
    [
      events,
      theme,
      cartOccasion,
      occasion,
      occasionReady,
      occasionTheme,
      occasionShift,
      cartIsPost,
      syncFromCart,
      setOccasion,
      rememberIntent,
      snowEnabled,
      setSnowEnabled,
    ]
  );

  return (
    <SeasonContext.Provider value={value}>
      {children}
      <OccasionSwitchDialog
        open={pendingSwitch !== null}
        eventName={pendingSwitch?.eventName ?? null}
        items={pendingSwitch?.items ?? []}
        onConfirm={() => settleSwitch(true)}
        onCancel={() => settleSwitch(false)}
      />
    </SeasonContext.Provider>
  );
}

const FALLBACK: SeasonContextValue = {
  events: [],
  theme: null,
  cartOccasion: null,
  occasion: null,
  occasionReady: true,
  occasionTheme: null,
  occasionShift: 0,
  cartIsPost: false,
  syncFromCart: () => {},
  setOccasion: async () => ({ ok: false, error: "Unavailable" }),
  rememberIntent: () => {},
  snowEnabled: false,
  setSnowEnabled: () => {},
};

/** Safe outside the provider (tests, isolated renders): behaves as "no season". */
export function useSeason(): SeasonContextValue {
  return useContext(SeasonContext) ?? FALLBACK;
}
