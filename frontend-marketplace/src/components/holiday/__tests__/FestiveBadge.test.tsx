import "@testing-library/jest-dom";
import React from "react";
import { render, screen } from "@testing-library/react";
import FestiveBadge from "../FestiveBadge";

describe("FestiveBadge", () => {
  it.each([undefined, null, "", "all"])("shows nothing for %p", (value) => {
    const { container } = render(<FestiveBadge availableFor={value} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the tree for Christmas-only products", () => {
    render(<FestiveBadge availableFor="christmas" />);
    const badge = screen.getByTestId("festive-badge");
    expect(badge).toHaveTextContent("🎄");
    expect(badge).not.toHaveTextContent("🎆");
    expect(badge).toHaveAccessibleName("Available for Christmas orders only");
  });

  it("shows the fireworks for New Year-only products", () => {
    render(<FestiveBadge availableFor="new_year" />);
    const badge = screen.getByTestId("festive-badge");
    expect(badge).toHaveTextContent("🎆");
    expect(badge).not.toHaveTextContent("🎄");
  });

  it("shows both for Christmas and New Year products", () => {
    render(<FestiveBadge availableFor="christmas_new_year" />);
    expect(screen.getByTestId("festive-badge")).toHaveTextContent("🎄🎆");
    expect(screen.getByTestId("festive-badge")).toHaveAccessibleName(
      "Available for Christmas & New Year orders only"
    );
  });
});
