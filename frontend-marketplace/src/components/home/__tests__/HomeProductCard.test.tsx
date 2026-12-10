import React from "react";
import { render, screen } from "@testing-library/react";
import HomeProductCard from "@/components/home/HomeProductCard";

// A Christmas basket (+15%) is being shopped for: the card must still show the regular price,
// because the holiday rate is one separate line at checkout and on the invoice.
jest.mock("@/contexts/SeasonContext", () => ({
  useSeason: () => ({
    occasion: { id: 1, name: "Christmas", theme: "christmas", surcharge_percent: "15" },
    cartIsPost: false,
  }),
}));

describe("HomeProductCard price", () => {
  it("shows the regular price during a holiday order", () => {
    render(<HomeProductCard product={{ id: 7, name: "Pelmeni", price: "10.00" }} />);
    expect(screen.getByText(/10\.00/)).toBeInTheDocument();
    expect(screen.queryByText(/11\.50/)).not.toBeInTheDocument();
  });
});
