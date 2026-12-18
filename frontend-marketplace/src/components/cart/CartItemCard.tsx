"use client";
import React, { memo, useCallback } from "react";
import { useTranslations } from "next-intl";
import Image from "next/image";
import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { Minus, Plus, Trash2, Bookmark } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { useWishlist } from "@/contexts/WishlistContext";
import { getPrimaryProductImageUrl } from "@/lib/productImageUrl";
import { getAuthUrl } from "@/utils/authHelpers";
import StorageBadge from "@/components/product/StorageBadge";
import { productHref } from "@/lib/productHref";

interface Product {
  id: number;
  slug?: string | null;
  name: string;
  price: string;
  image_url?: string | null;
  images?: (string | { image_url: string })[];
  primary_image?: string | null;
  description?: string;
  categories?: string[];
  storage?: string;
  storage_label?: string;
}

interface CartItemCardProps {
  product: Product;
  quantity: number;
  /** Units on this line currently free thanks to a promotion. */
  freeQuantity?: number;
  isRemoving: boolean;
  onRemove: (productId: number) => void;
  onDecreaseQuantity: (productId: number) => void;
  onIncreaseQuantity: (productId: number) => void;
  onSaveForLater: (productId: number) => void;
}

const CartItemCard = memo<CartItemCardProps>(
  ({
    product,
    quantity,
    freeQuantity = 0,
    isRemoving,
    onRemove,
    onDecreaseQuantity,
    onIncreaseQuantity,
    onSaveForLater,
  }) => {
    const t = useTranslations("cart.item");
    const displayName = product.name || t("fallbackName");
    const itemName = product.name || t("fallbackItem");
    const { addToWishlist } = useWishlist();
    const { user, token, loading: authLoading } = useAuth();
    const router = useRouter();
    const pathname = usePathname();

    const unitPrice = parseFloat(product.price) || 0;
    const lineTotal = unitPrice * quantity;
    const freeUnits =
      Number.isFinite(freeQuantity) && freeQuantity > 0 ? freeQuantity : 0;
    const imageUrl = getPrimaryProductImageUrl(product);

    const handleSaveForLater = useCallback(async () => {
      if (authLoading) return;
      if (!user || !token) {
        const next = pathname && pathname.startsWith("/") ? pathname : "/cart";
        router.push(getAuthUrl({ mode: "signin", next }));
        return;
      }
      try {
        await addToWishlist(product.id);
      } catch {
        // Wishlist add failed silently; still move to saved list
      }
      onSaveForLater(product.id);
    }, [
      authLoading,
      user,
      token,
      router,
      pathname,
      addToWishlist,
      product.id,
      onSaveForLater,
    ]);

    return (
      <article
        className={`p-4 sm:p-5 transition-all duration-300 ${
          isRemoving
            ? "opacity-0 -translate-x-2 pointer-events-none"
            : "opacity-100 translate-x-0"
        }`}
        style={{ borderBottom: "1px solid var(--sidebar-border)" }}
        aria-label={t("lineLabel", { name: displayName, quantity })}
      >
        <div className="flex gap-3 sm:gap-4">
          {/* Product image */}
          <Link
            href={productHref(product)}
            className="shrink-0"
            tabIndex={-1}
            aria-hidden="true"
          >
            {imageUrl ? (
              <Image
                src={imageUrl}
                alt={product.name || t("imageAlt")}
                width={88}
                height={88}
                className="w-[72px] h-[72px] sm:w-[88px] sm:h-[88px] object-cover rounded-xl"
              />
            ) : (
              <div
                className="w-[72px] h-[72px] sm:w-[88px] sm:h-[88px] rounded-xl flex items-center justify-center text-2xl"
                style={{ background: "var(--sidebar-bg)" }}
                aria-hidden="true"
              >
                🍽️
              </div>
            )}
          </Link>

          {/* Content */}
          <div className="flex-1 min-w-0">
            {/* Name + line total */}
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0 flex-1">
                <Link
                  href={productHref(product)}
                  className="font-semibold text-sm leading-snug hover:underline line-clamp-2 transition-colors"
                  style={{ color: "var(--foreground)" }}
                >
                  {displayName}
                </Link>
                <div className="mt-1 flex flex-wrap items-center gap-1.5">
                  <StorageBadge storage={product.storage} label={product.storage_label} />
                  {product.categories && product.categories.length > 0 && (
                    <span
                      className="text-xs"
                      style={{ color: "var(--muted-foreground)" }}
                    >
                      {product.categories[0]}
                    </span>
                  )}
                </div>
              </div>

              <div className="text-right shrink-0 ml-2">
                <p
                  className="font-bold text-base leading-tight"
                  style={{ color: "var(--foreground)" }}
                >
                  £{lineTotal.toFixed(2)}
                </p>
                {quantity > 1 && (
                  <p
                    className="text-xs leading-tight mt-0.5"
                    style={{ color: "var(--muted-foreground)" }}
                  >
                    {t("each", { price: `£${unitPrice.toFixed(2)}` })}
                  </p>
                )}
              </div>
            </div>

            {/* Quantity + actions */}
            <div className="mt-3 flex items-center justify-between gap-2">
              {/* Quantity stepper */}
              <div className="flex items-center gap-2">
                <div
                  className="flex items-center rounded-xl overflow-hidden"
                  style={{ border: "1px solid var(--sidebar-border)" }}
                  role="group"
                  aria-label={t("quantityControls", { name: itemName })}
                >
                  <button
                    onClick={() => onDecreaseQuantity(product.id)}
                    disabled={quantity <= 1}
                    aria-label={t("decrease", { name: itemName })}
                    className="flex items-center justify-center w-9 h-9 transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
                    style={{
                      background: "var(--sidebar-bg)",
                      color: "var(--foreground)",
                    }}
                  >
                    <Minus className="w-3.5 h-3.5" />
                  </button>
                  <span
                    className="w-9 text-center text-sm font-semibold select-none"
                    style={{ color: "var(--foreground)" }}
                    aria-live="polite"
                    aria-atomic="true"
                  >
                    {quantity}
                  </span>
                  <button
                    onClick={() => onIncreaseQuantity(product.id)}
                    aria-label={t("increase", { name: itemName })}
                    className="flex items-center justify-center w-9 h-9 transition-colors"
                    style={{
                      background: "var(--sidebar-bg)",
                      color: "var(--foreground)",
                    }}
                  >
                    <Plus className="w-3.5 h-3.5" />
                  </button>
                </div>
                {freeUnits > 0 && (
                  <span
                    className="inline-flex items-center rounded-lg px-2 py-1 text-xs font-bold tabular-nums"
                    style={{
                      background: "var(--success-bg)",
                      color: "var(--success-text)",
                      border: "1px solid var(--success-border)",
                    }}
                  >
                    {t("free", { count: freeUnits })}
                  </span>
                )}
              </div>

              {/* Save / Remove */}
              <div className="flex items-center gap-0.5">
                <button
                  onClick={handleSaveForLater}
                  aria-label={t("saveLabel", { name: itemName })}
                  className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-colors hover:bg-[var(--sidebar-bg)]"
                  style={{ color: "var(--muted-foreground)" }}
                >
                  <Bookmark className="w-3.5 h-3.5 shrink-0" />
                  <span>{t("save")}</span>
                </button>
                <button
                  onClick={() => onRemove(product.id)}
                  aria-label={t("removeLabel", { name: itemName })}
                  className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-all hover:opacity-70 active:scale-[0.97]"
                  style={{ color: "var(--destructive)" }}
                >
                  <Trash2 className="w-3.5 h-3.5 shrink-0" />
                  <span>{t("remove")}</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      </article>
    );
  }
);

CartItemCard.displayName = "CartItemCard";
export default CartItemCard;
