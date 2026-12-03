import type { ProductAvailability } from "@/lib/holidayApi";

/** Product shape returned from `/api/products/:id/` for wishlist display. */
export interface WishlistProduct {
  id: number;
  slug?: string | null;
  name: string;
  description?: string;
  price: string;
  categories?: string[];
  image_url?: string | null;
  images?: (string | { image_url: string })[];
  primary_image?: string | null;
  original_price?: string;
  discount_percentage?: number;
  in_stock?: boolean;
  stock_quantity?: number;
  /** Order types the product can be ordered for ("all" = every order). */
  available_for?: ProductAvailability;
}

export interface WishlistStatsData {
  totalItems: number;
  totalValue: number;
  categories: string[];
}
