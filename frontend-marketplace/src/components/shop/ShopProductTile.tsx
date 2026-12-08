"use client";

import React, { useCallback, useMemo, useState } from "react";
import { ShopProductCard } from "@/components/shop/ShopProductCard";
import type { ShopCatalogProduct } from "@/lib/shopCatalogClient";
import type { SignInPopupVariant } from "@/components/SignInPopup";

interface ShopProductTileProps {
  product: ShopCatalogProduct;
  user: { id: number } | null;
  onRequireSignIn: (variant: SignInPopupVariant) => void;
  /** Basket quantity by product id. Shared by every tile; a tile reads only its own ids. */
  quantityById: ReadonlyMap<number, number>;
  /** Wishlisted product ids. Shared by every tile; a tile reads only its own ids. */
  wishlistIds: ReadonlySet<number>;
  /** Must be referentially stable: the grid passes wrappers around the latest context. */
  addToCart: (productId: number, quantity?: number) => void;
  removeFromCart: (productId: number) => void;
  addToWishlist: (productId: number) => void;
  removeFromWishlist: (productId: number) => void;
}

/** Every product id this tile can stand for (its listed version and the other versions). */
function tileProductIds(product: ShopCatalogProduct): number[] {
  return [product.id, ...(product.options?.map((o) => o.id) ?? [])];
}

function ShopProductTile({
  product,
  user,
  onRequireSignIn,
  quantityById,
  wishlistIds,
  addToCart,
  removeFromCart,
  addToWishlist,
  removeFromWishlist,
}: ShopProductTileProps) {

  // Card with several sizes of one dish: start on the size that is
  // already in the basket, else on the version the API listed first.
  const options = product.options;
  const [pickedId, setPickedId] = useState<number | null>(null);
  const selectedId = useMemo(() => {
    if (pickedId != null) return pickedId;
    if (options && options.length > 1 && !quantityById.has(product.id)) {
      const inCart = options.find((o) => quantityById.has(o.id));
      if (inCart) return inCart.id;
    }
    return product.id;
  }, [pickedId, options, quantityById, product.id]);

  // The product the card currently stands for: every price, photo, badge, basket and
  // wishlist action below belongs to this exact version.
  const shown = useMemo<ShopCatalogProduct>(() => {
    if (selectedId === product.id) return product;
    const option = options?.find((o) => o.id === selectedId);
    if (!option) return product;
    return {
      ...product,
      id: option.id,
      // The card links to the selected version, not the one the API listed.
      slug: option.slug ?? null,
      name: option.name,
      price: option.price,
      description: option.description || null,
      storage: option.storage,
      storage_label: option.storage_label,
      filling: option.filling,
      size: option.size,
      primary_image: option.primary_image ?? null,
      image_url: null,
      images: option.primary_image ? [option.primary_image] : [],
      ships_by_post: option.ships_by_post,
      available_for: option.available_for ?? product.available_for,
    };
  }, [selectedId, product, options]);

  const cartQuantity = quantityById.get(shown.id) ?? 0;
  const inWishlist = wishlistIds.has(shown.id);

  const handleWishlistToggle = useCallback(() => {
    if (!user) {
      onRequireSignIn("wishlist");
      return;
    }
    if (inWishlist) removeFromWishlist(shown.id);
    else addToWishlist(shown.id);
  }, [user, inWishlist, removeFromWishlist, addToWishlist, shown.id, onRequireSignIn]);

  const handleAddToCart = useCallback(
    (e?: React.MouseEvent) => {
      e?.preventDefault?.();
      e?.stopPropagation?.();
      if (!user) {
        onRequireSignIn("cart");
        return;
      }
      addToCart(shown.id, 1);
    },
    [user, addToCart, shown.id, onRequireSignIn]
  );

  const handleRemoveFromCart = useCallback(
    (e?: React.MouseEvent) => {
      e?.preventDefault?.();
      e?.stopPropagation?.();
      if (!user) return;
      removeFromCart(shown.id);
    },
    [user, removeFromCart, shown.id]
  );

  return (
    <ShopProductCard
      product={shown}
      user={user}
      cartItemQuantity={cartQuantity}
      inWishlist={inWishlist}
      onWishlistToggle={handleWishlistToggle}
      onAddToCart={handleAddToCart}
      onRemoveFromCart={handleRemoveFromCart}
      onOptionSelect={setPickedId}
    />
  );
}

/**
 * Re-render only when something this tile shows changed. The basket and wishlist are
 * shared by all tiles, so with a plain ``memo`` adding one item to the basket would
 * re-render every card of the listing; here only the tile whose versions are affected
 * (and a tile whose default version depends on the basket) does.
 */
function tilePropsEqual(prev: ShopProductTileProps, next: ShopProductTileProps): boolean {
  if (
    prev.product !== next.product ||
    prev.user !== next.user ||
    prev.onRequireSignIn !== next.onRequireSignIn ||
    prev.addToCart !== next.addToCart ||
    prev.removeFromCart !== next.removeFromCart ||
    prev.addToWishlist !== next.addToWishlist ||
    prev.removeFromWishlist !== next.removeFromWishlist
  ) {
    return false;
  }
  if (prev.quantityById === next.quantityById && prev.wishlistIds === next.wishlistIds) {
    return true;
  }
  return tileProductIds(next.product).every(
    (id) =>
      prev.quantityById.get(id) === next.quantityById.get(id) &&
      prev.wishlistIds.has(id) === next.wishlistIds.has(id)
  );
}

export default React.memo(ShopProductTile, tilePropsEqual);
