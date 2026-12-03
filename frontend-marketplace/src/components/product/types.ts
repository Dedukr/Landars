import type { ProductAvailability } from "@/lib/holidayApi";

/** Promo definition from the API; absent when the product is not in a promotion. */
export interface ProductPromo {
  group?: string;
  label?: string;
  description?: string;
  group_size?: number;
  free_per_group?: number;
  paid_per_group?: number;
  badge?: string;
}

/** ``Product.storage`` from the API. */
export type ProductStorage = "frozen" | "ready";

/**
 * One sellable version of a dish on a shared card (a filling, size and storage
 * combination). Each option is a real product: own id, price, photo, description.
 */
export interface ProductOption {
  id: number;
  slug?: string | null;
  name: string;
  filling: string;
  size: string;
  storage: ProductStorage;
  storage_label: string;
  price: string;
  /** First ~240 characters of the option's own description. */
  description?: string;
  primary_image?: string | null;
  promo_group?: string;
  ships_by_post?: boolean;
  /** Order types this version can be ordered for ("all" = every order). */
  available_for?: ProductAvailability;
}

/** Card the product belongs to; ``null`` on the product when it is single. */
export interface ProductFamilyInfo {
  id: number;
  name: string;
  filling_label: string;
  size_label: string;
  fallback_image?: string | null;
}

/** Product shape from GET /api/products/:id/ (aligned with shop listing where possible). */
export interface ProductDetail {
  id: number;
  /** Page address (/product/<slug>). */
  slug?: string | null;
  name: string;
  description?: string | undefined;
  price: string;
  image_url?: string | null;
  images?: Array<{ image_url: string; sort_order?: number }> | string[];
  primary_image?: string | null;
  stock_quantity?: number;
  in_stock?: boolean;
  categories?: string[];
  sold_quantity?: number;
  sold_orders_count?: number;
  promo_group?: string;
  promo?: ProductPromo | null;
  storage?: ProductStorage;
  storage_label?: string;
  ships_by_post?: boolean;
  /** Order types the product can be ordered for ("all" = every order). */
  available_for?: ProductAvailability;
  filling?: string;
  size?: string;
  /** Present when this product shares its card with other versions. */
  family?: ProductFamilyInfo | null;
  /** All active versions on the card (empty when there is only one). */
  options?: ProductOption[];
  category?: {
    id: number;
    name: string;
  };
  specifications?: Record<string, string>;
  nutrition_info?: {
    calories?: number;
    protein?: number;
    carbs?: number;
    fat?: number;
  };
  allergens?: string[];
  ingredients?: string[];
  storage_instructions?: string;
  shelf_life?: string;
}
