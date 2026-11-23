"use client";
import { useMemo } from "react";
import { computeJerkyPromo, type JerkyPromoResult } from "@/lib/jerkyPromo";

interface Product {
  id: number;
  name: string;
  price: string;
  image_url?: string | null;
  images?: (string | { image_url: string })[];
  primary_image?: string | null;
  description?: string;
  categories?: string[];
  /** Computed marker from list/detail API when Jerky-group eligible. */
  promo_group?: string;
  promo?: { group?: string } | null;
  ships_by_post?: boolean;
}

interface CartItem {
  productId: number;
  quantity: number;
}

interface CartCalculations {
  subtotal: number;
  totalItems: number;
  cartProducts: Array<{
    id: number;
    name: string;
    price: number;
    categories: string[];
    quantity: number;
    promoGroup: string;
    shipsByPost: boolean;
  }>;
  /** Local promo estimate; server promo values take precedence when available. */
  promo: JerkyPromoResult;
}

export const useCartCalculations = (
  products: Product[],
  cart: CartItem[]
): CartCalculations => {
  return useMemo(() => {
    const subtotal = products.reduce((sum, product) => {
      const cartItem = cart.find((item) => item.productId === product.id);
      return sum + parseFloat(product.price) * (cartItem?.quantity || 0);
    }, 0);

    const totalItems = cart.reduce((sum, item) => sum + item.quantity, 0);

    const cartProducts = products.map((product) => ({
      id: product.id,
      name: product.name,
      price: parseFloat(product.price),
      categories: product.categories || [],
      quantity: cart.find((item) => item.productId === product.id)?.quantity || 0,
      // Prefer API ``promo.group`` (category-group eligibility); fall back to
      // computed ``promo_group`` for older cached listing rows.
      promoGroup: product.promo?.group || product.promo_group || "",
      shipsByPost: product.ships_by_post === true,
    }));

    const promo = computeJerkyPromo(
      cartProducts.map((product) => ({
        productId: product.id,
        price: product.price,
        quantity: product.quantity,
        promoGroup: product.promoGroup,
      }))
    );

    return {
      subtotal,
      totalItems,
      cartProducts,
      promo,
    };
  }, [products, cart]);
};
