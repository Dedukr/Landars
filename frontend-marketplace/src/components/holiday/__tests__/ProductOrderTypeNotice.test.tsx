import "@testing-library/jest-dom";
import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import ProductOrderTypeNotice from "../ProductOrderTypeNotice";
import FestiveTag from "../FestiveTag";
import type { HolidayEvent } from "@/lib/holidayApi";

const mockSetOccasion = jest.fn();
let mockSeason: {
  events: HolidayEvent[];
  occasion: HolidayEvent | null;
  occasionReady: boolean;
};
jest.mock("@/contexts/SeasonContext", () => ({
  useSeason: () => ({ ...mockSeason, setOccasion: mockSetOccasion }),
}));
jest.mock("sonner", () => ({ toast: { error: jest.fn() } }));

const CHRISTMAS: HolidayEvent = {
  id: 1,
  name: "Christmas",
  theme: "christmas",
  emoji: "🎄",
  label: "🎄 Christmas",
  surcharge_percent: "15",
  delivery_window_label: "",
};
const NEW_YEAR: HolidayEvent = {
  ...CHRISTMAS,
  id: 2,
  name: "New Year",
  theme: "new_year",
  emoji: "🎆",
  label: "🎆 New Year",
};

beforeEach(() => {
  jest.clearAllMocks();
  mockSetOccasion.mockResolvedValue({ ok: true, cart: {} });
  mockSeason = { events: [CHRISTMAS, NEW_YEAR], occasion: null, occasionReady: true };
});

describe("ProductOrderTypeNotice", () => {
  it("offers to switch a regular order to the order type the product needs", async () => {
    render(<ProductOrderTypeNotice availableFor="christmas" />);
    expect(screen.getByText(/Available for Christmas orders only/)).toBeInTheDocument();
    expect(screen.queryByText("Order for New Year")).not.toBeInTheDocument();

    fireEvent.click(screen.getByText("Order for Christmas"));
    await waitFor(() => expect(mockSetOccasion).toHaveBeenCalledWith(1));
  });

  it("offers every order type that can include a shared festive product", () => {
    render(<ProductOrderTypeNotice availableFor="christmas_new_year" />);
    expect(screen.getByText("Order for Christmas")).toBeInTheDocument();
    expect(screen.getByText("Order for New Year")).toBeInTheDocument();
  });

  it("says which order type the customer is on when it is the wrong festive one", () => {
    mockSeason.occasion = NEW_YEAR;
    render(<ProductOrderTypeNotice availableFor="christmas" />);
    expect(screen.getByText(/you are ordering for New Year/)).toBeInTheDocument();
  });

  it("says so when the needed order type is not open", () => {
    mockSeason.events = [NEW_YEAR];
    render(<ProductOrderTypeNotice availableFor="christmas" />);
    expect(screen.getByText(/ordering isn't open right now/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it.each([
    ["all", null],
    ["regular", null],
    ["christmas", CHRISTMAS],
    ["new_year", NEW_YEAR],
    ["christmas_new_year", NEW_YEAR],
    [undefined, null],
  ])("stays out of the way for %s on a matching order", (availableFor, occasion) => {
    mockSeason.occasion = occasion;
    const { container } = render(<ProductOrderTypeNotice availableFor={availableFor} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("offers to switch a festive order back to regular for a regular-only product", async () => {
    mockSeason.occasion = CHRISTMAS;
    render(<ProductOrderTypeNotice availableFor="regular" />);
    expect(screen.getByText(/Available for regular orders only/)).toBeInTheDocument();
    expect(screen.getByText(/you are ordering for Christmas/)).toBeInTheDocument();
    expect(screen.queryByText("Order for Christmas")).not.toBeInTheDocument();

    fireEvent.click(screen.getByText("Order as regular"));
    await waitFor(() => expect(mockSetOccasion).toHaveBeenCalledWith(null));
  });

  it("waits until the basket's order type is known", () => {
    mockSeason.occasionReady = false;
    const { container } = render(<ProductOrderTypeNotice availableFor="christmas" />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("FestiveTag", () => {
  it("labels festive products", () => {
    render(<FestiveTag availableFor="christmas_new_year" />);
    expect(screen.getByText("Christmas & New Year")).toBeInTheDocument();
  });

  it("does not label ordinary products", () => {
    const { container } = render(<FestiveTag availableFor="all" />);
    expect(container).toBeEmptyDOMElement();
  });
});
