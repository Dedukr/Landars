import {
  eventsForProduct,
  isOccasionDecorated,
  festiveAvailabilityLabel,
  holidayFeeAmount,
  holidayUnitPrice,
  orderTypeErrorMessage,
  percentOf,
  pickSeasonTheme,
  productAvailableForOccasion,
  PRODUCT_UNAVAILABLE_CODE,
  type HolidayEvent,
} from "@/lib/holidayApi";
import { calculateTotalPrice } from "@/utils/deliveryFeeCalculator";

function event(theme: HolidayEvent["theme"], id = 1): HolidayEvent {
  return {
    id,
    name: theme === "christmas" ? "Christmas" : "New Year",
    theme,
    emoji: theme === "christmas" ? "🎄" : "🎆",
    label: theme === "christmas" ? "🎄 Christmas" : "🎆 New Year",
    surcharge_percent: "15",
    delivery_window_label: "",
  };
}

describe("pickSeasonTheme", () => {
  it("is regular when no holiday is on", () => {
    expect(pickSeasonTheme([])).toBeNull();
  });

  it("prefers Christmas while it is on", () => {
    expect(pickSeasonTheme([event("new_year", 2), event("christmas")])).toBe(
      "christmas"
    );
  });

  it("switches to New Year once only New Year is on", () => {
    expect(pickSeasonTheme([event("new_year")])).toBe("new_year");
  });
});

describe("holiday rate maths", () => {
  it("reads the percent from the event", () => {
    expect(percentOf(event("christmas"))).toBe(15);
    expect(percentOf(null)).toBe(0);
  });

  it("adds 15% to the items subtotal, rounded to pence", () => {
    expect(holidayFeeAmount(40, 15)).toBe(6);
    expect(holidayFeeAmount(96, 15)).toBe(14.4);
    expect(holidayFeeAmount(33.33, 15)).toBe(5);
    expect(holidayFeeAmount(0, 15)).toBe(0);
  });

  it("rounds half pennies to even, like the server", () => {
    expect(holidayFeeAmount(0.3, 15)).toBe(0.04); // 4.5p -> 4p
    expect(holidayFeeAmount(0.1, 15)).toBe(0.02); // 1.5p -> 2p
  });

  it("shows the holiday unit price", () => {
    expect(holidayUnitPrice(10, 15)).toBe(11.5);
    expect(holidayUnitPrice(6.99, 15)).toBe(8.04);
    expect(holidayUnitPrice(9.9, 15)).toBe(11.38); // 1138.5p -> even
  });

  it("includes the holiday fee in the basket total and stacks with discounts", () => {
    // 96 + 14.40 holiday + 10 delivery - 9.60 coupon - 6 promo (server: 104.80)
    expect(calculateTotalPrice(96, 10, 9.6, 6, 14.4)).toBeCloseTo(104.8, 2);
    expect(calculateTotalPrice(40, 10)).toBe(50);
  });
});

describe("product availability by order type", () => {
  const christmas = event("christmas", 1);
  const newYear = event("new_year", 2);

  // [availability, regular, Christmas, New Year]
  const matrix: Array<[string, boolean, boolean, boolean]> = [
    ["all", true, true, true],
    ["regular", true, false, false],
    ["christmas", false, true, false],
    ["new_year", false, false, true],
    ["christmas_new_year", false, true, true],
  ];

  it.each(matrix)("%s", (availability, regular, onChristmas, onNewYear) => {
    expect(productAvailableForOccasion(availability, null)).toBe(regular);
    expect(productAvailableForOccasion(availability, christmas)).toBe(onChristmas);
    expect(productAvailableForOccasion(availability, newYear)).toBe(onNewYear);
  });

  it("treats products without the field (old cached payloads) as available everywhere", () => {
    expect(productAvailableForOccasion(undefined, null)).toBe(true);
    expect(productAvailableForOccasion(null, christmas)).toBe(true);
    expect(productAvailableForOccasion("something_new", null)).toBe(true);
  });

  it("lists the open events a product can be ordered for", () => {
    const events = [christmas, newYear];
    expect(eventsForProduct("christmas", events)).toEqual([christmas]);
    expect(eventsForProduct("christmas_new_year", events)).toEqual(events);
    expect(eventsForProduct("new_year", [christmas])).toEqual([]);
  });

  it("labels festive products only", () => {
    expect(festiveAvailabilityLabel("all")).toBeNull();
    expect(festiveAvailabilityLabel(undefined)).toBeNull();
    expect(festiveAvailabilityLabel("christmas")).toBe("Christmas");
    expect(festiveAvailabilityLabel("new_year")).toBe("New Year");
    expect(festiveAvailabilityLabel("christmas_new_year")).toBe("Christmas & New Year");
  });

  it("reads the server's refusal message", () => {
    const error = {
      response: {
        status: 400,
        data: { code: PRODUCT_UNAVAILABLE_CODE, error: "Cake isn't available for regular orders." },
      },
    };
    expect(orderTypeErrorMessage(error)).toBe("Cake isn't available for regular orders.");
    expect(orderTypeErrorMessage({ response: { data: { error: "other" } } })).toBeNull();
    expect(orderTypeErrorMessage(new Error("network"))).toBeNull();
  });
});

describe("isOccasionDecorated", () => {
  it("dresses customer pages", () => {
    for (const path of ["/", "/shop", "/shop/", "/product/4/", "/cart", "/checkout", "/orders/9"]) {
      expect(isOccasionDecorated(path)).toBe(true);
    }
    expect(isOccasionDecorated(null)).toBe(true);
  });

  it("leaves staff tools and the festival till alone", () => {
    for (const path of [
      "/festival",
      "/festival/",
      "/festival-menu",
      "/festival-menu/anything",
      "/admin",
      "/admin-panel/reviews",
    ]) {
      expect(isOccasionDecorated(path)).toBe(false);
    }
  });

  it("does not mistake a similar prefix for a staff page", () => {
    expect(isOccasionDecorated("/festivals-and-fairs")).toBe(true);
    expect(isOccasionDecorated("/administration-of-orders")).toBe(true);
  });
});
