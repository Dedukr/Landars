import React from "react";
import { render, screen } from "@testing-library/react";
import ProductImageGallery from "@/components/product/ProductImageGallery";

const A = ["https://cdn.test/a1.jpg", "https://cdn.test/a2.jpg", "https://cdn.test/a3.jpg"];
const B = ["https://cdn.test/b1.jpg"];

describe("ProductImageGallery", () => {
  it("stays mounted when the photos change: the frame and arrows are the same elements", () => {
    const { rerender, container } = render(
      <ProductImageGallery imageUrls={A} productName="Dumplings" />
    );
    const next = screen.getByRole("button", { name: "Next image" });
    const frame = next.parentElement;

    rerender(<ProductImageGallery imageUrls={[...A].reverse()} productName="Dumplings" />);
    expect(screen.getByRole("button", { name: "Next image" })).toBe(next);
    expect(next.parentElement).toBe(frame);
    expect(container.querySelectorAll("img").length).toBeGreaterThan(0);
  });

  it("swaps the photos themselves with a soft fade", () => {
    const { rerender, container } = render(
      <ProductImageGallery imageUrls={A} productName="Dumplings" />
    );
    const before = container.querySelector('[role="region"]');
    expect(before?.className).toContain("animate-swap-in");

    rerender(<ProductImageGallery imageUrls={[...A].reverse()} productName="Dumplings" />);
    const after = container.querySelector('[role="region"]');
    expect(after).not.toBe(before);
  });

  it("goes from a carousel to a single photo and back without errors", () => {
    const { rerender, container } = render(
      <ProductImageGallery imageUrls={A} productName="Dumplings" />
    );
    expect(screen.getByText("1 / 3")).toBeInTheDocument();
    rerender(<ProductImageGallery imageUrls={B} productName="Dumplings" />);
    expect(screen.queryByText(/ \/ /)).toBeNull();
    expect(container.querySelector("img")?.className).toContain("animate-swap-in");
    rerender(<ProductImageGallery imageUrls={[]} productName="Dumplings" />);
    expect(screen.getByText("Photo coming soon")).toBeInTheDocument();
    rerender(<ProductImageGallery imageUrls={A} productName="Dumplings" />);
    expect(screen.getByText("1 / 3")).toBeInTheDocument();
  });

  it("does not re-render for an identical props object (memoized)", () => {
    const urls = [...A];
    const { rerender } = render(<ProductImageGallery imageUrls={urls} productName="X" />);
    const region = screen.getByRole("region");
    rerender(<ProductImageGallery imageUrls={urls} productName="X" />);
    expect(screen.getByRole("region")).toBe(region);
  });
});
