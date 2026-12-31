import "@testing-library/jest-dom";
import React from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { SeasonProvider, useSeason, type OccasionResult } from "../SeasonContext";
import { httpClient } from "@/utils/httpClient";
import {
  fetchHolidayEvents,
  UNAVAILABLE_ITEMS_CODE,
  type CartHolidayFields,
  type HolidayEvent,
} from "@/lib/holidayApi";

jest.mock("@/utils/httpClient", () => ({
  httpClient: { get: jest.fn(), put: jest.fn() },
}));

let mockUser: { id: number } | null = null;
jest.mock("@/contexts/AuthContext", () => ({
  useAuth: () => ({ user: mockUser, loading: false }),
}));

const mockReloadCart = jest.fn().mockResolvedValue(undefined);
const mockCart: never[] = [];
jest.mock("@/contexts/CartContext", () => ({
  useCart: () => ({ cart: mockCart, reloadCart: mockReloadCart }),
}));

jest.mock("@/lib/holidayApi", () => ({
  ...jest.requireActual("@/lib/holidayApi"),
  fetchHolidayEvents: jest.fn(),
}));

const get = httpClient.get as jest.Mock;
const put = httpClient.put as jest.Mock;
const fetchEvents = fetchHolidayEvents as jest.Mock;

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

let results: OccasionResult[] = [];

function Probe() {
  const season = useSeason();
  const choose = (id: number | null) =>
    void season.setOccasion(id).then((result) => results.push(result));
  return (
    <div>
      <span data-testid="occasion">{season.occasion?.name ?? "regular"}</span>
      <span data-testid="ready">{String(season.occasionReady)}</span>
      <button onClick={() => choose(1)}>choose christmas</button>
      <button onClick={() => choose(2)}>choose new year</button>
      <button onClick={() => choose(null)}>choose regular</button>
    </div>
  );
}

async function renderSeason() {
  render(
    <SeasonProvider>
      <Probe />
    </SeasonProvider>
  );
  // Events (and, signed in, the basket) have loaded.
  await waitFor(() => expect(screen.getByTestId("ready")).toHaveTextContent("true"));
  await act(async () => {});
}

function conflict(items: Array<{ product_id: number; name: string; quantity?: string }>) {
  return Object.assign(new Error("Not available"), {
    response: {
      status: 409,
      data: { code: UNAVAILABLE_ITEMS_CODE, error: "Not available", unavailable_items: items },
    },
  });
}

function basket(event: HolidayEvent | null): CartHolidayFields {
  return { holiday_event: event, is_home_delivery: true };
}

beforeEach(() => {
  jest.clearAllMocks();
  window.localStorage.clear();
  results = [];
  mockUser = null;
  fetchEvents.mockResolvedValue([CHRISTMAS, NEW_YEAR]);
});

describe("order type for a guest", () => {
  it("shops the chosen order type without touching any basket", async () => {
    await renderSeason();
    expect(screen.getByTestId("occasion")).toHaveTextContent("regular");

    fireEvent.click(screen.getByText("choose christmas"));
    await waitFor(() => expect(screen.getByTestId("occasion")).toHaveTextContent("Christmas"));
    expect(put).not.toHaveBeenCalled();
    expect(window.localStorage.getItem("landars_holiday_intent")).toBe("1");

    fireEvent.click(screen.getByText("choose regular"));
    await waitFor(() => expect(screen.getByTestId("occasion")).toHaveTextContent("regular"));
    expect(window.localStorage.getItem("landars_holiday_intent")).toBeNull();
  });

  it("remembers the choice across a reload", async () => {
    window.localStorage.setItem("landars_holiday_intent", "2");
    await renderSeason();
    await waitFor(() => expect(screen.getByTestId("occasion")).toHaveTextContent("New Year"));
  });

  it("falls back to regular when the saved event is no longer open", async () => {
    window.localStorage.setItem("landars_holiday_intent", "99");
    await renderSeason();
    expect(screen.getByTestId("occasion")).toHaveTextContent("regular");
  });
});

describe("order type for a signed-in customer", () => {
  beforeEach(() => {
    mockUser = { id: 7 };
  });

  it("follows the basket's order type", async () => {
    get.mockResolvedValue(basket(CHRISTMAS));
    await renderSeason();
    await waitFor(() => expect(screen.getByTestId("occasion")).toHaveTextContent("Christmas"));
  });

  it("switches straight away when every product fits", async () => {
    get.mockResolvedValue(basket(null));
    put.mockResolvedValue(basket(CHRISTMAS));
    await renderSeason();

    fireEvent.click(screen.getByText("choose christmas"));
    await waitFor(() => expect(screen.getByTestId("occasion")).toHaveTextContent("Christmas"));

    expect(put).toHaveBeenCalledTimes(1);
    expect(put).toHaveBeenCalledWith("/api/cart/", { holiday_event: 1 });
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(mockReloadCart).not.toHaveBeenCalled();
  });

  it("asks before dropping products, and drops them only once confirmed", async () => {
    get.mockResolvedValue(basket(CHRISTMAS));
    put
      .mockRejectedValueOnce(
        conflict([{ product_id: 5, name: "Christmas Cake", quantity: "2.00" }])
      )
      .mockResolvedValueOnce(basket(null));
    await renderSeason();
    await waitFor(() => expect(screen.getByTestId("occasion")).toHaveTextContent("Christmas"));

    fireEvent.click(screen.getByText("choose regular"));

    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText("Christmas Cake")).toBeInTheDocument();
    expect(within(dialog).getByText("Switch to regular orders?")).toBeInTheDocument();
    // Nothing changed yet: one request, still a Christmas basket.
    expect(put).toHaveBeenCalledTimes(1);
    expect(put).toHaveBeenLastCalledWith("/api/cart/", { holiday_event: null });
    expect(screen.getByTestId("occasion")).toHaveTextContent("Christmas");

    fireEvent.click(within(dialog).getByText("Remove and switch"));

    await waitFor(() => expect(screen.getByTestId("occasion")).toHaveTextContent("regular"));
    expect(put).toHaveBeenCalledTimes(2);
    expect(put).toHaveBeenLastCalledWith("/api/cart/", {
      holiday_event: null,
      remove_unavailable: true,
    });
    expect(mockReloadCart).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(results).toEqual([{ ok: true, cart: basket(null) }]);
  });

  it("keeps the order type and the basket when the customer cancels", async () => {
    get.mockResolvedValue(basket(CHRISTMAS));
    put.mockRejectedValueOnce(conflict([{ product_id: 5, name: "Christmas Cake" }]));
    await renderSeason();
    await waitFor(() => expect(screen.getByTestId("occasion")).toHaveTextContent("Christmas"));

    fireEvent.click(screen.getByText("choose new year"));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByText("Keep my current order"));

    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(put).toHaveBeenCalledTimes(1);
    expect(mockReloadCart).not.toHaveBeenCalled();
    expect(screen.getByTestId("occasion")).toHaveTextContent("Christmas");
    expect(results).toEqual([{ ok: false, error: "", cancelled: true }]);
  });

  it("reports other refusals as errors, without a dialog", async () => {
    get.mockResolvedValue(basket(null));
    put.mockRejectedValueOnce(
      Object.assign(new Error("closed"), {
        response: { status: 400, data: { error: "New Year orders are closed." } },
      })
    );
    await renderSeason();

    fireEvent.click(screen.getByText("choose new year"));
    await waitFor(() => expect(results).toHaveLength(1));
    expect(results[0]).toEqual({ ok: false, error: "New Year orders are closed." });
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(screen.getByTestId("occasion")).toHaveTextContent("regular");
  });

  it("applies a guest's saved choice once they sign in", async () => {
    window.localStorage.setItem("landars_holiday_intent", "2");
    get.mockResolvedValue(basket(null));
    put.mockResolvedValue(basket(NEW_YEAR));
    await renderSeason();

    await waitFor(() => expect(screen.getByTestId("occasion")).toHaveTextContent("New Year"));
    expect(put).toHaveBeenCalledWith("/api/cart/", { holiday_event: 2 });
    expect(window.localStorage.getItem("landars_holiday_intent")).toBeNull();
  });
});
