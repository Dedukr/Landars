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

  // Frozen / ready-to-eat family: the card can switch between versions. Start on a
  // version that is already in the basket, else the one the API listed.
  const variants = product.variants;
  const [pickedId, setPickedId] = useState<number | null>(null);
  const selectedId = useMemo(() => {
    if (pickedId != null) return pickedId;
    if (variants && variants.length > 1 && !cart.some((i) => i.productId === product.id)) {
      const inCart = variants.find((v) => cart.some((i) => i.productId === v.id));
      if (inCart) return inCart.id;
    }
    return product.id;
  }, [pickedId, variants, cart, product.id]);

  const shown = useMemo<ShopCatalogProduct>(() => {
    if (selectedId === product.id) return product;
    const variant = variants?.find((v) => v.id === selectedId);
    if (!variant) return product;
    return {
      ...product,
      id: variant.id,
      price: variant.price,
      storage: variant.storage,
      storage_label: variant.storage_label,
    };
  }, [selectedId, product, variants]);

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
      onVariantSelect={setPickedId}
    />
  );
}

export default React.memo(ShopProductTile);
