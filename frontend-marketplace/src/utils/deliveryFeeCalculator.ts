/**
 * Delivery Fee Calculator (cart UI hints).
 * Post-delivery charges on the server use Sendcloud `/shipping-price` plus
 * `POST_DELIVERY_SENDCLOUD_MARKUP_PERCENT` (default 20%) — see
 * `ShippingService.get_delivery_fee_by_weight` / checkout quotes.
 *
 * Post delivery applies only when every product in the basket has ``ships_by_post``
 * (the same rule the API uses at checkout).
 */

export const FREE_HOME_DELIVERY_THRESHOLD = 200;
export const HOME_DELIVERY_FEE = 10;

export interface CartProduct {
  id: number;
  name: string;
  price: number;
  categories: string[];
  quantity: number;
  /** Optional unit weight (kg) for parcel estimate; when set, total weight uses Σ(weight×qty). */
  weightKg?: number;
  /** Promo group flag from the API (e.g. `jerky_5_1`); empty when not in a promo. */
  promoGroup?: string;
  /** Product can be sent by post (API ``ships_by_post``). */
  shipsByPost?: boolean;
}

/**
 * Why the delivery fee is what it is, as a message key under `cart.deliveryReason`
 * plus its values. The UI turns it into text in the visitor's language.
 */
export type DeliveryReason =
  | { key: "empty" }
  | { key: "postOverweight"; values: { maxKg: number } }
  | { key: "postAtCheckout" }
  | { key: "homeFree"; values: { threshold: string } }
  | { key: "homeStandard"; values: { fee: string } };

export const MAX_POST_PARCEL_KG = 20;

export interface DeliveryFeeCalculation {
  deliveryFee: number;
  isHomeDelivery: boolean;
  allPostDelivery: boolean;
  qualifiesForFreeHomeDelivery: boolean;
  totalWeight: number;
  hasSausages: boolean;
  reason: DeliveryReason;
  dependsOnCourier: boolean;
  overweight: boolean;
}

function estimatedParcelWeightKg(products: CartProduct[]): number {
  const hasUnitWeights = products.some(
    (p) => typeof p.weightKg === "number" && p.weightKg > 0
  );
  if (hasUnitWeights) {
    return products.reduce(
      (sum, p) =>
        sum +
        (typeof p.weightKg === "number" && p.weightKg > 0 ? p.weightKg : 0) *
          p.quantity,
      0
    );
  }
  return products.reduce((sum, product) => sum + product.quantity, 0);
}

/**
 * Calculate delivery fee based on cart contents.
 * Post delivery: actual fee comes from the API at checkout (Sendcloud + markup).
 */
export function calculateDeliveryFee(
  products: CartProduct[]
): DeliveryFeeCalculation {
  const totalWeight = estimatedParcelWeightKg(products);

  const subtotal = products.reduce(
    (sum, product) => sum + product.price * product.quantity,
    0
  );

  let deliveryFee = 0;
  let isHomeDelivery = true;
  let reason: DeliveryReason;
  let hasSausages = false;
  let dependsOnCourier = false;
  let overweight = false;

  const allPostDelivery =
    products.length > 0 && products.every((p) => p.shipsByPost === true);

  if (allPostDelivery) {
    isHomeDelivery = false;
    hasSausages = true;

    if (totalWeight > MAX_POST_PARCEL_KG) {
      deliveryFee = 0;
      overweight = true;
      dependsOnCourier = true;
      reason = { key: "postOverweight", values: { maxKg: MAX_POST_PARCEL_KG } };
    } else {
      deliveryFee = 0;
      dependsOnCourier = true;
      reason = { key: "postAtCheckout" };
    }
  } else {
    isHomeDelivery = true;
    if (subtotal >= FREE_HOME_DELIVERY_THRESHOLD) {
      deliveryFee = 0;
      reason = { key: "homeFree", values: { threshold: `£${FREE_HOME_DELIVERY_THRESHOLD}` } };
    } else {
      deliveryFee = HOME_DELIVERY_FEE;
      reason = { key: "homeStandard", values: { fee: `£${HOME_DELIVERY_FEE}` } };
    }
  }

  const qualifiesForFreeHomeDelivery =
    !allPostDelivery && subtotal >= FREE_HOME_DELIVERY_THRESHOLD;

  return {
    deliveryFee,
    isHomeDelivery,
    allPostDelivery: Boolean(allPostDelivery),
    qualifiesForFreeHomeDelivery,
    totalWeight,
    hasSausages,
    reason,
    dependsOnCourier,
    overweight,
  };
}

/**
 * Get delivery fee breakdown for display
 */
export function getDeliveryFeeBreakdown(calculation: DeliveryFeeCalculation) {
  return {
    fee: calculation.deliveryFee,
    type: calculation.isHomeDelivery ? ("home" as const) : ("post" as const),
    weight: calculation.totalWeight,
    hasSausages: calculation.hasSausages,
    reason: calculation.reason,
    isFree: calculation.deliveryFee === 0,
    dependsOnCourier: calculation.dependsOnCourier,
    overweight: calculation.overweight,
  };
}

/**
 * Calculate total order price including delivery fee and discounts
 * Matches Order.total_price = sum_price + delivery_fee - discount - promo_discount
 */
export function calculateTotalPrice(
  subtotal: number,
  deliveryFee: number,
  discount: number = 0,
  promoDiscount: number = 0,
  holidayFee: number = 0
): number {
  return subtotal + holidayFee + deliveryFee - discount - promoDiscount;
}
