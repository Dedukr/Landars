"use client";

import React, { useCallback, useMemo, useState } from "react";
import { useCart } from "@/contexts/CartContext";
import { useWishlist } from "@/contexts/WishlistContext";
import { ShopProductCard } from "@/components/shop/ShopProductCard";
import type { ShopCatalogProduct } from "@/lib/shopCatalogClient";
import type { SignInPopupVariant } from "@/components/SignInPopup";

interface ShopProductTileProps {
  product: ShopCatalogProduct;
  user: { id: number } | null;
  onRequireSignIn: (variant: SignInPopupVariant) => void;
}

function ShopProductTile({
  product,
  user,
  onRequireSignIn,
}: ShopProductTileProps) {
  const { cart, addToCart, removeFromCart } = useCart();
  const { isInWishlist, addToWishlist, removeFromWishlist } = useWishlist();

  // Card with several versions (filling / size / frozen / ready): start on one that is
  // already in the basket, else on the version the API listed first.
  const options = product.options;
  const [pickedId, setPickedId] = useState<number | null>(null);
  const selectedId = useMemo(() => {
    if (pickedId != null) return pickedId;
    if (options && options.length > 1 && !cart.some((i) => i.productId === product.id)) {
      const inCart = options.find((o) => cart.some((i) => i.productId === o.id));
      if (inCart) return inCart.id;
    }
    return product.id;
  }, [pickedId, options, cart, product.id]);

  // The product the card currently stands for: every price, photo, badge, basket and
  // wishlist action below belongs to this exact version.
  const shown = useMemo<ShopCatalogProduct>(() => {
    if (selectedId === product.id) return product;
    const option = options?.find((o) => o.id === selectedId);
    if (!option) return product;
    return {
      ...product,
      id: option.id,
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
    };
  }, [selectedId, product, options]);

  const cartItem = cart.find((item) => item.productId === shown.id);
  const inWishlist = isInWishlist(shown.id);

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
      cartItemQuantity={cartItem?.quantity ?? 0}
      inWishlist={inWishlist}
      onWishlistToggle={handleWishlistToggle}
      onAddToCart={handleAddToCart}
      onRemoveFromCart={handleRemoveFromCart}
      onOptionSelect={setPickedId}
    />
  );
}

export default React.memo(ShopProductTile);
