import { calculateDeliveryFee, type CartProduct } from "@/utils/deliveryFeeCalculator";

const line = (overrides: Partial<CartProduct>): CartProduct => ({
  id: 1,
  name: "Item",
  price: 10,
  categories: [],
  quantity: 1,
  ...overrides,
});

describe("calculateDeliveryFee post delivery", () => {
  it("uses post delivery when every product ships by post", () => {
    const result = calculateDeliveryFee([
      line({ id: 1, shipsByPost: true }),
      line({ id: 2, shipsByPost: true }),
    ]);
    expect(result.allPostDelivery).toBe(true);
    expect(result.isHomeDelivery).toBe(false);
  });

  it("falls back to home delivery when any product cannot be posted", () => {
    const result = calculateDeliveryFee([
      line({ id: 1, shipsByPost: true }),
      line({ id: 2, shipsByPost: false }),
    ]);
    expect(result.allPostDelivery).toBe(false);
    expect(result.deliveryFee).toBe(10);
  });

  it("ignores category names (post delivery is a product flag now)", () => {
    const result = calculateDeliveryFee([line({ categories: ["Meat Snacks"] })]);
    expect(result.allPostDelivery).toBe(false);
  });
});
