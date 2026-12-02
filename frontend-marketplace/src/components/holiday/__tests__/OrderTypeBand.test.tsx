import "@testing-library/jest-dom";
import React from "react";
import { render, screen } from "@testing-library/react";
import OrderTypeBand from "../OrderTypeBand";
import SeasonAtmosphere from "../SeasonAtmosphere";
import type { HolidayEvent, HolidayTheme } from "@/lib/holidayApi";

let mockPath = "/about";
jest.mock("next/navigation", () => ({ usePathname: () => mockPath }));

let mockSeason: {
  occasion: HolidayEvent | null;
  occasionTheme: HolidayTheme | null;
  occasionShift: number;
  snowEnabled: boolean;
};
jest.mock("@/contexts/SeasonContext", () => ({ useSeason: () => mockSeason }));

const CHRISTMAS: HolidayEvent = {
  id: 1,
  name: "Christmas",
  theme: "christmas",
  emoji: "🎄",
  label: "🎄 Christmas",
  surcharge_percent: "15",
  delivery_window_label: "Delivered 23–25 December",
};
const NEW_YEAR: HolidayEvent = {
  ...CHRISTMAS,
  id: 2,
  name: "New Year",
  theme: "new_year",
  label: "🎆 New Year",
  surcharge_percent: "10",
  delivery_window_label: "",
};

beforeEach(() => {
  mockPath = "/about";
  mockSeason = {
    occasion: CHRISTMAS,
    occasionTheme: "christmas",
    occasionShift: 0,
    snowEnabled: true,
  };
});

describe("OrderTypeBand", () => {
  it("says which order is being built, with its window, rate and a way back to the picker", () => {
    render(<OrderTypeBand />);
    expect(screen.getByLabelText("You are ordering for Christmas")).toBeInTheDocument();
    expect(screen.getByText("Christmas order")).toBeInTheDocument();
    expect(screen.getByText("Delivered 23–25 December")).toBeInTheDocument();
    expect(screen.getByText("+15% holiday rate")).toBeInTheDocument();
    // Next adds or drops the trailing slash per config; the anchor is what matters.
    expect(screen.getByRole("link", { name: "Change" }).getAttribute("href")).toMatch(
      /^\/shop\/?#order-type$/
    );
  });

  it("uses the order type's own theme and leaves out details the event does not have", () => {
    mockSeason = { ...mockSeason, occasion: NEW_YEAR, occasionTheme: "new_year" };
    const { container } = render(<OrderTypeBand />);
    expect(container.querySelector(".occ-band--new_year")).toBeInTheDocument();
    expect(screen.getByText("New Year order")).toBeInTheDocument();
    expect(screen.queryByText(/Delivered/)).not.toBeInTheDocument();
  });

  it("is absent for a regular order", () => {
    mockSeason = { ...mockSeason, occasion: null, occasionTheme: null };
    const { container } = render(<OrderTypeBand />);
    expect(container).toBeEmptyDOMElement();
  });

  it.each(["/shop", "/shop/", "/cart", "/checkout"])(
    "stays out of the way on %s, where the picker already shows the order type",
    (path) => {
      mockPath = path;
      const { container } = render(<OrderTypeBand />);
      expect(container).toBeEmptyDOMElement();
    }
  );
});

describe("SeasonAtmosphere", () => {
  it("dresses the page in the order type's theme", () => {
    const { container } = render(<SeasonAtmosphere />);
    const layer = container.querySelector(".occ-atmosphere");
    expect(layer).toHaveClass("occ-atmosphere--christmas");
    expect(layer).toHaveAttribute("aria-hidden", "true");
    expect(layer).toHaveAttribute("data-motes", "on");
    expect(container.querySelectorAll(".occ-strand")).toHaveLength(2);
    expect(container.querySelector(".occ-shift")).not.toBeInTheDocument();
  });

  it("plays the light sweep only after the customer picks an order type", () => {
    mockSeason = { ...mockSeason, occasionShift: 1 };
    const { container } = render(<SeasonAtmosphere />);
    expect(container.querySelector(".occ-shift")).toBeInTheDocument();
  });

  it("switches the drifting motes off with the visitor's snow setting", () => {
    mockSeason = { ...mockSeason, snowEnabled: false };
    const { container } = render(<SeasonAtmosphere />);
    expect(container.querySelector(".occ-atmosphere")).toHaveAttribute("data-motes", "off");
  });

  it("renders nothing for a regular order", () => {
    mockSeason = { ...mockSeason, occasion: null, occasionTheme: null };
    const { container } = render(<SeasonAtmosphere />);
    expect(container).toBeEmptyDOMElement();
  });
});
