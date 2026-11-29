import React from "react";
import { act, render, screen, waitFor } from "@testing-library/react";
import ProductReviewBlock from "@/components/ProductReviewBlock";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn() }),
  usePathname: () => "/product/1/",
}));
jest.mock("@/contexts/AuthContext", () => ({ useAuth: () => ({ user: null }) }));
jest.mock("@/utils/authHelpers", () => ({ getAuthUrl: () => "/auth" }));
jest.mock("@/utils/httpClient", () => ({ httpClient: { post: jest.fn() } }));
jest.mock("@/utils/uploadReviewImage", () => ({ uploadReviewImages: jest.fn() }));
jest.mock("@/components/reviews/ReviewPhotoPicker", () => ({
  __esModule: true,
  default: () => null,
  ReviewPhotoGallery: () => null,
}));

const review = (id: number) => ({
  id,
  user: 1,
  user_name: "Alice",
  product: 1,
  product_name: "Dumplings",
  review_type: "product",
  rating: 5,
  title: "",
  comment: `Great ${id}`,
  is_approved: true,
  is_featured: false,
  created_at: new Date().toISOString(),
});

function mockReviews() {
  const fn = jest.fn(async (url: string) => ({
    ok: true,
    status: 200,
    json: async () => [review(Number(/products\/(\d+)\//.exec(url)?.[1]))],
  })) as unknown as jest.Mock;
  global.fetch = fn as unknown as typeof fetch;
  return fn;
}

describe("ProductReviewBlock", () => {
  it("does not reload (or blank) the reviews when only the version changes", async () => {
    const fetchMock = mockReviews();
    const { rerender } = render(<ProductReviewBlock productId={1} reviewsKey="card-9" />);
    await screen.findByText("Great 1");
    expect(fetchMock).toHaveBeenCalledTimes(1);

    rerender(<ProductReviewBlock productId={2} reviewsKey="card-9" />);
    await act(async () => {});
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Great 1")).toBeInTheDocument();
    expect(screen.queryByText("Loading reviews…")).toBeNull();
  });

  it("loads the list again for a different card", async () => {
    const fetchMock = mockReviews();
    const { rerender } = render(<ProductReviewBlock productId={1} reviewsKey="card-9" />);
    await screen.findByText("Great 1");
    rerender(<ProductReviewBlock productId={50} reviewsKey="card-10" />);
    await screen.findByText("Great 50");
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect((fetchMock.mock.calls[1][0] as string)).toContain("/api/products/50/reviews/");
  });

  it("falls back to the product id as the list key", async () => {
    const fetchMock = mockReviews();
    const { rerender } = render(<ProductReviewBlock productId={1} />);
    await screen.findByText("Great 1");
    rerender(<ProductReviewBlock productId={2} />);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
  });
});
