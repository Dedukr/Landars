"use client";

import { memo } from "react";
import { useTranslations } from "next-intl";
import { WishlistItemCard } from "./WishlistItemCard";
import type { WishlistProduct } from "@/lib/wishlistTypes";

interface WishlistGridProps {
  products: WishlistProduct[];
  removingIds: Set<number>;
  onRemove: (productId: number) => void;
  onAddedToBasket?: (productName: string) => void;
}

const WishlistGrid = memo(function WishlistGrid({
  products,
  removingIds,
  onRemove,
  onAddedToBasket,
}: WishlistGridProps) {
  const t = useTranslations("wishlist");
  return (
    <section aria-label={t("gridLabel", { count: products.length })}>
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4 gap-4 sm:gap-5 md:gap-6">
        {products.map((product) => (
          <WishlistItemCard
            key={product.id}
            product={product}
            isRemoving={removingIds.has(product.id)}
            onRemove={onRemove}
            onAddedToBasket={onAddedToBasket}
          />
        ))}
      </div>
    </section>
  );
});

export default WishlistGrid;
