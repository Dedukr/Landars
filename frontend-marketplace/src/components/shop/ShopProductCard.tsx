"use client";

import React, { memo } from "react";
import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { Heart } from "lucide-react";
import ShopProductImage from "@/components/shop/ShopProductImage";
import { Button } from "@/components/ui/Button";
import { AddToCartButton } from "@/components/ui/AddToCartButton";
import FestiveBadge, { festiveSymbols } from "@/components/holiday/FestiveBadge";
import FestiveTag from "@/components/holiday/FestiveTag";
import type { ProductAvailability } from "@/lib/holidayApi";
import StorageBadge from "@/components/product/StorageBadge";
import ProductOptionPicker from "@/components/product/ProductOptionPicker";
import type {
  ProductFamilyInfo,
  ProductOption,
  ProductStorage,
} from "@/components/product/types";
import { productHref } from "@/lib/productHref";

export interface ShopProductDto {
  id: number;
  slug?: string | null;
  name: string;
  description?: string | null;
  price: string;
  image_url?: string | null;
  images?: (string | { image_url: string })[];
  primary_image?: string | null;
  categories?: string[];
  stock_quantity?: number;
  sold_quantity?: number;
  sold_orders_count?: number;
  storage?: ProductStorage;
  storage_label?: string;
  ships_by_post?: boolean;
  /** Order types the product can be ordered for ("all" = every order). */
  available_for?: ProductAvailability;
  filling?: string;
  size?: string;
  family?: ProductFamilyInfo | null;
  options?: ProductOption[];
}

function collectImageUrls(product: ShopProductDto): string[] {
  if (product.images && product.images.length > 0) {
    const mapped = product.images
      .map((img) => {
        if (typeof img === "string") return img;
        if (img && typeof img === "object" && img !== null && "image_url" in img)
          return String((img as { image_url: string }).image_url);
        return null;
      })
      .filter((url): url is string => Boolean(url?.trim()));
    if (mapped.length) return mapped;
  }
  const single = product.image_url || product.primary_image;
  return single ? [single] : [];
}

interface ShopProductCardProps {
  product: ShopProductDto;
  user: { id: number } | null;
  cartItemQuantity: number;
  inWishlist: boolean;
  onWishlistToggle: () => void;
  onAddToCart: (e?: React.MouseEvent) => void;
  onRemoveFromCart: (e?: React.MouseEvent) => void;
  /** Switch the card to another size of the dish (only dishes that differ by size alone). */
  onOptionSelect?: (productId: number) => void;
}

function ShopProductCard({
  product,
  user,
  cartItemQuantity,
  inWishlist,
  onWishlistToggle,
  onAddToCart,
  onRemoveFromCart,
  onOptionSelect,
}: ShopProductCardProps) {
  const t = useTranslations("productCard");
  const urls = collectImageUrls(product);
  const mainImage = urls[0] ?? product.family?.fallback_image ?? null;
  const categoryLabel =
    product.categories && product.categories.length > 0
      ? product.categories[0]
      : null;

  // Always the regular price: a holiday rate is one separate line at checkout, not per product.
  const priceNum = product.price ? parseFloat(String(product.price)) : NaN;
  const priceDisplay = Number.isFinite(priceNum)
    ? `£${priceNum.toFixed(2)}`
    : t("seeDetails");

  // A size card stands for the whole dish, so it is titled by the dish, not by the size
  // that happens to be selected; every other card is one product.
  const hasOptions = Boolean(product.options && product.options.length > 1);
  const title = hasOptions && product.family ? product.family.name : product.name;

  const outOfStock =
    typeof product.stock_quantity === "number" && product.stock_quantity <= 0;

  return (
    <article
      className={[
        "season-frame group relative flex flex-col rounded-xl sm:rounded-2xl border overflow-hidden shadow-sm transition-all duration-200",
        "hover:shadow-lg sm:hover:-translate-y-0.5",
        "min-h-0 sm:min-h-[22rem]",
        "focus-within:ring-2 focus-within:ring-[var(--ring)] focus-within:ring-offset-2 focus-within:ring-offset-[var(--background)]",
      ].join(" ")}
      style={{
        background: "var(--card-bg)",
        borderColor: "var(--sidebar-border)",
        color: "var(--foreground)",
      }}
      data-product-id={product.id}
    >
      <div className="absolute top-1.5 right-1.5 sm:top-2.5 sm:right-2.5 z-10">
        <button
          type="button"
          onClick={(e) => {
            e.preventDefault();
            e.stopPropagation();
            onWishlistToggle();
          }}
          className="inline-flex items-center justify-center w-8 h-8 sm:w-11 sm:h-11 rounded-full backdrop-blur-sm transition-transform hover:scale-105 active:scale-95"
          style={{
            background: "var(--card-bg)",
            border: "1px solid var(--sidebar-border)",
            boxShadow: "var(--card-shadow)",
            color: inWishlist ? "var(--destructive)" : "var(--muted-foreground)",
          }}
          aria-label={
            user
              ? inWishlist
                ? t("wishlistRemove")
                : t("wishlistSave")
              : t("wishlistSignIn")
          }
          aria-pressed={inWishlist}
        >
          <Heart
            className={`w-4 h-4 sm:w-5 sm:h-5 ${inWishlist ? "fill-current" : ""}`}
            strokeWidth={2}
            aria-hidden
          />
        </button>
      </div>

      <Link
        href={productHref(product)}
        prefetch={false}
        className="relative block shrink-0 aspect-square w-full outline-none bg-[var(--sidebar-bg)]"
        aria-label={t("view", { name: product.name })}
      >
        <ShopProductImage src={mainImage} alt={product.name} />
        <StorageBadge
          storage={product.storage}
          label={product.storage_label}
          className="absolute top-1.5 left-1.5 sm:top-2.5 sm:left-2.5 z-[1] shadow-sm"
        />
        <FestiveBadge
          availableFor={product.available_for}
          className="absolute bottom-1.5 right-1.5 sm:bottom-2.5 sm:right-2.5 z-[2]"
        />
        <div
          className={[
            "absolute inset-x-0 bottom-0 hidden sm:flex flex-wrap gap-1.5 px-3 pb-3 pt-6 bg-gradient-to-t from-black/50 to-transparent opacity-95 pointer-events-none",
            festiveSymbols(product.available_for).length > 0 ? "pr-16" : "",
          ].join(" ")}
        >
          {categoryLabel && (
            <span
              className="rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide"
              style={{
                background: "var(--info-bg)",
                color: "var(--foreground)",
                border: "1px solid var(--sidebar-border)",
              }}
            >
              {categoryLabel}
            </span>
          )}
          {urls.length > 1 && (
            <span
              className="rounded-full px-2 py-0.5 text-[10px] font-medium"
              style={{
                background: "var(--card-bg)",
                color: "var(--muted-foreground)",
              }}
            >
              {t("photos", { count: urls.length })}
            </span>
          )}
        </div>
      </Link>

      <div className="flex flex-1 flex-col p-2.5 pt-2 sm:p-4 sm:pt-3">
        <Link
          href={productHref(product)}
          prefetch={false}
          className="outline-none rounded-md focus-visible:ring-2 focus-visible:ring-[var(--ring)]"
        >
          <h3
            className="font-semibold text-xs sm:text-base leading-snug line-clamp-2 mb-1 sm:mb-2"
            style={{ color: "var(--foreground)" }}
          >
            {title}
          </h3>
          {product.description ? (
            <p
              className="text-xs sm:text-sm leading-relaxed line-clamp-4 mb-2 sm:mb-4"
              style={{ color: "var(--muted-foreground)" }}
            >
              {product.description}
            </p>
          ) : (
            <div className="mb-2 sm:mb-4" aria-hidden />
          )}
        </Link>

        <FestiveTag
          availableFor={product.available_for}
          className="self-start mb-2 sm:mb-3"
        />

        {onOptionSelect && hasOptions ? (
          <ProductOptionPicker
            options={product.options!}
            selectedId={product.id}
            onSelect={onOptionSelect}
            fillingLabel={product.family?.filling_label}
            sizeLabel={product.family?.size_label}
            className="mb-2 sm:mb-3"
          />
        ) : null}

        <div
          className="mt-auto flex flex-col gap-2 sm:gap-3 pt-2 border-t"
          style={{ borderColor: "var(--sidebar-border)" }}
        >
          <div className="flex items-end justify-between gap-2">
            <div>
              <p
                className="hidden sm:block text-[10px] font-semibold uppercase tracking-wider mb-0.5"
                style={{ color: "var(--muted-foreground)" }}
              >
                {t("price")}
              </p>
              <p
                className="text-base sm:text-xl font-bold tabular-nums"
                style={{ color: "var(--primary)" }}
              >
                {priceDisplay}
              </p>
            </div>
          </div>
          <div className="flex flex-col sm:flex-row gap-2 sm:items-center sm:justify-between">
            <Link
              href={productHref(product)}
              prefetch={false}
              className="hidden sm:inline text-sm font-medium underline-offset-4 hover:underline shrink-0"
              style={{ color: "var(--accent)" }}
            >
              {t("viewDetails")}
            </Link>
            <div className="flex-1 min-w-0 flex justify-end">
              {cartItemQuantity > 0 ? (
                <AddToCartButton
                  compact
                  inCart
                  quantity={cartItemQuantity}
                  onAdd={onAddToCart}
                  onRemove={onRemoveFromCart}
                />
              ) : (
                <Button
                  variant="primary"
                  size="sm"
                  disabled={outOfStock}
                  onClick={onAddToCart}
                  className="w-full sm:w-auto min-h-[36px] sm:min-h-[44px] text-xs sm:text-sm px-2 sm:px-3"
                >
                  {outOfStock ? t("unavailable") : t("addToBasket")}
                </Button>
              )}
            </div>
          </div>
        </div>
      </div>
    </article>
  );
}

export { ShopProductCard };
export default memo(ShopProductCard);
