"use client";
import { useMemo } from "react";
import {
  calculateDeliveryFee,
  getDeliveryFeeBreakdown,
  calculateTotalPrice,
  type CartProduct,
  type DeliveryFeeCalculation,
} from "@/utils/deliveryFeeCalculator";

interface UseDeliveryFeeProps {
  products: CartProduct[];
  subtotal: number;
  discount?: number;
  promoDiscount?: number;
  /** Holiday rate in money (Christmas / New Year baskets). */
  holidayFee?: number;
}

interface UseDeliveryFeeReturn {
  deliveryCalculation: DeliveryFeeCalculation;
  deliveryBreakdown: ReturnType<typeof getDeliveryFeeBreakdown>;
  totalPrice: number;
}

export function useDeliveryFee({
  products,
  subtotal,
  discount = 0,
  promoDiscount = 0,
  holidayFee = 0,
}: UseDeliveryFeeProps): UseDeliveryFeeReturn {
  const deliveryCalculation = useMemo((): DeliveryFeeCalculation => {
    if (products.length === 0) {
      return {
        deliveryFee: 0,
        isHomeDelivery: true,
        allPostDelivery: false,
        qualifiesForFreeHomeDelivery: false,
        totalWeight: 0,
        hasSausages: false,
        reason: { key: "empty" },
        dependsOnCourier: false,
        overweight: false,
      };
    }

    return calculateDeliveryFee(products);
  }, [products]);

  const deliveryBreakdown = useMemo(() => {
    return getDeliveryFeeBreakdown(deliveryCalculation);
  }, [deliveryCalculation]);

  const totalPrice = useMemo(() => {
    return calculateTotalPrice(
      subtotal,
      deliveryCalculation.deliveryFee,
      discount,
      promoDiscount,
      deliveryCalculation.allPostDelivery ? 0 : holidayFee
    );
  }, [
    subtotal,
    deliveryCalculation.deliveryFee,
    deliveryCalculation.allPostDelivery,
    discount,
    promoDiscount,
    holidayFee,
  ]);

  return {
    deliveryCalculation,
    deliveryBreakdown,
    totalPrice,
  };
}
