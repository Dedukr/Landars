"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { usePathname } from "next/navigation";
import Link from "next/link";
import { Heart, ShoppingBag } from "lucide-react";
import { useCart } from "@/contexts/CartContext";
import { useWishlist } from "@/contexts/WishlistContext";
import { useProductDetail } from "@/hooks/useProductDetail";
import { useAuth } from "@/contexts/AuthContext";
import { useSeason } from "@/contexts/SeasonContext";
import { applySeasonPercent, useSeasonPercent } from "@/components/holiday/SeasonCardDecor";
import FestiveTag from "@/components/holiday/FestiveTag";
import { Ornament } from "@/components/holiday/SeasonArt";
import ProductOrderTypeNotice from "@/components/holiday/ProductOrderTypeNotice";
import { productAvailableForOccasion } from "@/lib/holidayApi";
import SignInPopup, { type SignInPopupVariant } from "@/components/SignInPopup";
import ProductRecommendations from "@/components/ProductRecommendations";
import ProductReviewBlock from "@/components/ProductReviewBlock";
import { Button } from "@/components/ui/Button";
import type { ProductDetail } from "@/components/product/types";
import {
  isJerkyPromoProduct,
  jerkyPromoPillLabel,
  JERKY_PROMO_DESCRIPTION,
} from "@/lib/jerkyPromo";
import { collectProductImageUrls } from "@/components/product/collectProductImageUrls";
import ProductDetailSkeleton from "@/components/product/ProductDetailSkeleton";
import ProductNotFoundState from "@/components/product/ProductNotFoundState";
import ProductImageGallery from "@/components/product/ProductImageGallery";
import ProductTrustStrip from "@/components/product/ProductTrustStrip";
import ProductDetailsAccordion from "@/components/product/ProductDetailsAccordion";
import MobileProductActionBar from "@/components/product/MobileProductActionBar";
import StorageBadge from "@/components/product/StorageBadge";
import ProductOptionPicker from "@/components/product/ProductOptionPicker";
import {
  prefetchSiblingDetails,
  fetchProductDetail,
  productIdForRef,
  productRefFromPath,
  replaceProductUrl,
  seedProductDetail,
} from "@/lib/productDetailClient";

function normalizeDescription(raw: unknown): string | null {
  if (raw == null) return null;
  const s = String(raw).trim();
  return s.length ? s : null;
}

function priceDisplay(price: string | undefined, holidayPercent: number): string | null {
  if (price == null || price === "") return null;
  const n = applySeasonPercent(parseFloat(String(price)), holidayPercent);
  return Number.isFinite(n) ? `£${n.toFixed(2)}` : null;
}

function stockUnavailable(product: ProductDetail): boolean {
  if (product.in_stock === false) return true;
  if (typeof product.stock_quantity === "number" && product.stock_quantity <= 0) return true;
  return false;
}

function lowStock(product: ProductDetail): boolean {
  if (typeof product.stock_quantity !== "number") return false;
  return product.stock_quantity > 0 && product.stock_quantity < 5;
}

function promoOffer(
  product: ProductDetail
): { pill: string; description: string } | null {
  const group = product.promo?.group ?? product.promo_group;
  if (!isJerkyPromoProduct(group)) return null;
  return {
    pill:
      product.promo?.badge?.trim() ||
      jerkyPromoPillLabel(
        product.promo?.group_size,
        product.promo?.free_per_group
      ),
    description: product.promo?.description?.trim() || JERKY_PROMO_DESCRIPTION,
  };
}

interface ProductPageClientProps {
  /** The slug (or an old numeric id) in the URL the page was rendered for. */
  routeId: string;
  /** The product as the server saw it (``null`` when it could not be loaded there). */
  initialProduct: ProductDetail | null;
}

export default function ProductPageClient({
  routeId,
  initialProduct,
}: ProductPageClientProps) {
  const pathname = usePathname();
  const { cart, addToCart, removeFromCart } = useCart();
  const { wishlist, addToWishlist, removeFromWishlist, isInWishlist } = useWishlist();
  const { user } = useAuth();
  const { occasion, occasionReady } = useSeason();

  // The URL is the source of truth for *which version* is open. Choosing another
  // filling / size / frozen / ready only rewrites the address (no Next navigation, no
  // server round trip) and swaps the parts of the page that belong to the version.
  const [productId, setProductId] = useState<number | null>(() => {
    const ref = productRefFromPath(pathname) ?? routeId;
    return productIdForRef(ref, initialProduct) ?? initialProduct?.id ?? null;
  });
  // The server could not load the product for this slug: resolve the slug here.
  const [resolving, setResolving] = useState(() => productId === null && !!routeId);
  useEffect(() => {
    if (productId !== null) {
      setResolving(false);
      return;
    }
    const controller = new AbortController();
    fetchProductDetail(productRefFromPath(pathname) ?? routeId, { signal: controller.signal })
      .then((detail) => {
        seedProductDetail(detail);
        setProductId(detail.id);
      })
      .catch(() => {})
      .finally(() => {
        if (!controller.signal.aborted) setResolving(false);
      });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [productId]);

  const { product, status, pending, retry } = useProductDetail(productId, initialProduct);

  useEffect(() => {
    // Back / forward between addresses of this card.
    const ref = productRefFromPath(pathname);
    if (!ref) return;
    const id = productIdForRef(ref, product);
    if (id !== null) setProductId((current) => (current === id ? current : id));
  }, [pathname, product]);

  const [signInPopupVariant, setSignInPopupVariant] =
    useState<SignInPopupVariant | null>(null);
  const [quantity, setQuantity] = useState(1);

  // Opened through an address the product no longer has (client-side load): show the
  // current one. Addresses of this card's other versions are left alone.
  useEffect(() => {
    const ref = productRefFromPath(pathname);
    if (!ref || !product?.slug || pending) return;
    if (productIdForRef(ref, product) === null) replaceProductUrl(product.slug);
  }, [pathname, product, pending]);

  const selectedId = product?.id ?? null;
  useEffect(() => {
    setQuantity(1);
  }, [selectedId]);

  const handleOptionSelect = useCallback(
    (id: number) => {
      setProductId(id);
      const option = product?.options?.find((o) => o.id === id);
      replaceProductUrl(option?.slug || id);
    },
    [product]
  );

  // Warm the other versions of this card so picking one is instant.
  useEffect(() => {
    if (!product || product.id !== selectedId) return;
    return prefetchSiblingDetails(product);
  }, [product, selectedId]);

  useEffect(() => {
    if (!product?.name) return;
    document.title = `${product.name} | Landar's Food`;
    let meta = document.querySelector('meta[name="description"]');
    if (!meta) {
      meta = document.createElement("meta");
      meta.setAttribute("name", "description");
      document.head.appendChild(meta);
    }
    const desc = normalizeDescription(product.description);
    meta.setAttribute(
      "content",
      desc ? `${product.name} — ${desc.slice(0, 155)}` : `${product.name} — Landar's Food`
    );
  }, [product]);

  const imageUrls = useMemo(
    () => (product ? collectProductImageUrls(product) : []),
    [product]
  );
  const description = useMemo(
    () => (product ? normalizeDescription(product.description) : null),
    [product]
  );
  // Holiday order types show the holiday price instead of the regular one.
  const holidayPercent = useSeasonPercent();
  const priceStr = useMemo(
    () => (product ? priceDisplay(product.price, holidayPercent) : null),
    [product, holidayPercent]
  );
  const unavailable = useMemo(
    () => (product ? stockUnavailable(product) : true),
    [product]
  );
  const low = useMemo(() => (product ? lowStock(product) : false), [product]);
  // The basket's order type (regular / Christmas / New Year) may not include this product.
  const orderTypeBlocked = Boolean(
    product &&
      occasionReady &&
      !productAvailableForOccasion(product.available_for, occasion)
  );
  // A product limited to some order types waits for the basket's order type first.
  const orderTypePending = Boolean(
    product &&
      !occasionReady &&
      product.available_for &&
      product.available_for !== "all"
  );
  const cannotOrder = unavailable || orderTypeBlocked || orderTypePending;
  // Versions on the card that this order type can include (the open one always stays).
  const visibleOptions = useMemo(
    () =>
      (product?.options ?? []).filter(
        (o) => o.id === product?.id || productAvailableForOccasion(o.available_for, occasion)
      ),
    [product, occasion]
  );
  const promo = useMemo(() => (product ? promoOffer(product) : null), [product]);
  const cartQuantity = useMemo(
    () => (product ? cart.find((item) => item.productId === product.id)?.quantity || 0 : 0),
    [cart, product]
  );
  const categoryBadge = useMemo(() => {
    if (!product) return null;
    return (
      product.category?.name?.trim() ||
      (product.categories && product.categories[0]?.trim()) ||
      null
    );
  }, [product]);

  // Suggestions leave out this dish (every version), what is in the basket and the wishlist.
  const excludeIds = useMemo(
    () => [
      ...(product ? [product.id, ...(product.options ?? []).map((o) => o.id)] : []),
      ...cart.map((item) => item.productId),
      ...wishlist,
    ],
    [product, cart, wishlist]
  );

  // Reviews belong to the whole card: they do not reload when only the version changes.
  const reviewsKey = product?.family?.id ? `card-${product.family.id}` : product?.id;

  const handleWishlistClick = () => {
    if (!user) {
      setSignInPopupVariant("wishlist");
      return;
    }
    if (!product) return;
    if (isInWishlist(product.id)) removeFromWishlist(product.id);
    else addToWishlist(product.id);
  };

  const handleAddToCart = () => {
    if (!product) return;
    if (stockUnavailable(product) || orderTypeBlocked || orderTypePending) return;
    if (!user) {
      setSignInPopupVariant("cart");
      return;
    }
    addToCart(product.id, quantity);
  };

  const handleQuantityChange = (newQuantity: number) => {
    if (newQuantity >= 1 && newQuantity <= 99) setQuantity(newQuantity);
  };

  if (status === "loading" || (resolving && productId === null)) {
    return <ProductDetailSkeleton />;
  }

  if (status === "failed") {
    return (
      <div
        className="min-h-[70vh] flex flex-col items-center justify-center px-4 py-16"
        style={{ background: "var(--background)" }}
      >
        <div
          className="max-w-md w-full rounded-2xl border p-8 text-center shadow-sm"
          style={{
            background: "var(--card-bg)",
            borderColor: "var(--sidebar-border)",
          }}
        >
          <h1 className="text-xl font-semibold mb-2" style={{ color: "var(--foreground)" }}>
            Something went wrong
          </h1>
          <p className="text-sm mb-6" style={{ color: "var(--muted-foreground)" }}>
            We could not load this product. Please check your connection and try again.
          </p>
          <div className="flex flex-col sm:flex-row gap-3 justify-center">
            <Button variant="primary" size="md" onClick={retry}>
              Try again
            </Button>
            <Button variant="outline" size="md" asChild>
              <Link href="/shop/">Back to shop</Link>
            </Button>
          </div>
        </div>
      </div>
    );
  }

  if (status === "not_found" || !product) {
    return <ProductNotFoundState />;
  }

  return (
    <div
      className="min-h-screen pb-32 lg:pb-10"
      style={{ background: "var(--background)" }}
    >
      <div
        className="border-b"
        style={{
          background: "var(--card-bg)",
          borderColor: "var(--sidebar-border)",
        }}
      >
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-3 sm:py-4">
          <Link
            href="/shop/"
            className="inline-flex items-center gap-1.5 text-sm font-medium mb-3 lg:mb-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] rounded-md"
            style={{ color: "var(--accent)" }}
          >
            ← Back to shop
          </Link>
        </div>
      </div>

      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6 lg:py-10">
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 lg:gap-12 lg:items-start">
          <div>
            <ProductImageGallery imageUrls={imageUrls} productName={product.name} />
          </div>

          <div className="flex flex-col gap-4 lg:gap-5 min-w-0" aria-busy={pending}>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="flex flex-wrap gap-2 items-center min-w-0">
                {categoryBadge && (
                  <span
                    className="inline-flex rounded-full px-2.5 py-1 text-xs font-semibold uppercase tracking-wide"
                    style={{
                      background: "var(--sidebar-bg)",
                      color: "var(--foreground)",
                      border: "1px solid var(--sidebar-border)",
                    }}
                  >
                    {categoryBadge}
                  </span>
                )}
                {unavailable && (
                  <span
                    className="inline-flex rounded-full px-2.5 py-1 text-xs font-semibold"
                    style={{ background: "var(--destructive)", color: "white" }}
                  >
                    Unavailable
                  </span>
                )}
                {!unavailable && low && (
                  <span
                    className="inline-flex rounded-full px-2.5 py-1 text-xs font-semibold"
                    style={{
                      background: "var(--info-bg)",
                      color: "var(--info-text)",
                      border: "1px solid var(--info-border)",
                    }}
                  >
                    Low stock
                  </span>
                )}
                <FestiveTag availableFor={product.available_for} />
                {promo && (
                  <span
                    className="inline-flex rounded-full px-2.5 py-1 text-xs font-bold uppercase tracking-wide"
                    style={{
                      background: "var(--success-bg)",
                      color: "var(--success-text)",
                      border: "1px solid var(--success-border)",
                    }}
                    title={promo.description}
                  >
                    {promo.pill}
                  </span>
                )}
              </div>
              <button
                type="button"
                onClick={handleWishlistClick}
                className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full border transition-transform hover:scale-105 active:scale-95 focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]"
                style={{
                  borderColor: "var(--sidebar-border)",
                  background: "var(--card-bg)",
                  color: isInWishlist(product.id) ? "var(--destructive)" : "var(--muted-foreground)",
                  boxShadow: "var(--card-shadow)",
                }}
                aria-label={
                  user
                    ? isInWishlist(product.id)
                      ? "Remove from wishlist"
                      : "Save to wishlist"
                    : "Sign in to save to wishlist"
                }
                aria-pressed={isInWishlist(product.id)}
              >
                <Heart className={`h-5 w-5 ${isInWishlist(product.id) ? "fill-current" : ""}`} strokeWidth={2} />
              </button>
            </div>

            <h1
              className="text-2xl sm:text-3xl lg:text-4xl font-bold tracking-tight text-balance leading-tight"
              style={{ color: "var(--foreground)" }}
            >
              {product.family?.name ?? product.name}
            </h1>
            <Ornament className="season-flourish -mt-2" />

            {product.family && visibleOptions.length > 1 ? (
              <div className="space-y-2">
                <p
                  key={product.id}
                  className="text-sm font-medium animate-swap-in"
                  style={{ color: "var(--muted-foreground)" }}
                >
                  {product.name}
                </p>
                <ProductOptionPicker
                  options={visibleOptions}
                  selectedId={product.id}
                  onSelect={handleOptionSelect}
                  fillingLabel={product.family.filling_label}
                  sizeLabel={product.family.size_label}
                  size="md"
                  className="max-w-xl"
                />
              </div>
            ) : (
              <StorageBadge
                storage={product.storage}
                label={product.storage_label}
                size="md"
                className="self-start"
              />
            )}

            {priceStr ? (
              <p
                key={product.id}
                className="text-3xl sm:text-4xl font-bold tabular-nums animate-swap-in"
                style={{ color: "var(--accent)" }}
              >
                {priceStr}
              </p>
            ) : (
              <p className="text-lg font-medium" style={{ color: "var(--muted-foreground)" }}>
                See details for pricing
              </p>
            )}

            <ProductOrderTypeNotice availableFor={product.available_for} />

            {promo && (
              <p
                className="text-sm font-semibold -mt-2"
                style={{ color: "var(--success-text)" }}
              >
                {promo.description} — applied automatically in your basket.
              </p>
            )}

            {description && (
              <div
                className="rounded-2xl border p-4 sm:p-5"
                style={{
                  background: "var(--card-bg)",
                  borderColor: "var(--sidebar-border)",
                  boxShadow: "var(--card-shadow)",
                }}
              >
                <h2 className="text-sm font-semibold uppercase tracking-wider mb-2" style={{ color: "var(--muted-foreground)" }}>
                  About this item
                </h2>
                <p
                  key={product.id}
                  className="text-sm sm:text-base leading-relaxed whitespace-pre-wrap break-words animate-swap-in"
                  style={{ color: "var(--foreground)" }}
                >
                  {description}
                </p>
              </div>
            )}

            <div className="hidden lg:block space-y-4 pt-1">
              <div
                className="rounded-2xl border p-5 sm:p-6"
                style={{
                  background: "var(--card-bg)",
                  borderColor: "var(--sidebar-border)",
                  boxShadow: "var(--card-shadow)",
                }}
              >
                <p className="text-xs font-semibold uppercase tracking-wider mb-3" style={{ color: "var(--muted-foreground)" }}>
                  Quantity
                </p>
                <div className="flex flex-wrap items-center gap-4">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => handleQuantityChange(quantity - 1)}
                      disabled={quantity <= 1 || cannotOrder}
                      className="flex h-11 w-11 items-center justify-center rounded-full border text-lg font-semibold disabled:opacity-40"
                      style={{
                        borderColor: "var(--sidebar-border)",
                        background: "var(--sidebar-bg)",
                        color: "var(--foreground)",
                      }}
                      aria-label="Decrease quantity"
                    >
                      −
                    </button>
                    <span
                      className="min-w-[2.5rem] text-center text-base font-semibold tabular-nums"
                      style={{ color: "var(--foreground)" }}
                    >
                      {quantity}
                    </span>
                    <button
                      type="button"
                      onClick={() => handleQuantityChange(quantity + 1)}
                      disabled={quantity >= 99 || cannotOrder}
                      className="flex h-11 w-11 items-center justify-center rounded-full border text-lg font-semibold disabled:opacity-40"
                      style={{
                        borderColor: "var(--sidebar-border)",
                        background: "var(--sidebar-bg)",
                        color: "var(--foreground)",
                      }}
                      aria-label="Increase quantity"
                    >
                      +
                    </button>
                  </div>
                  <Button
                    variant="primary"
                    size="lg"
                    className="min-w-[12rem] flex-1 sm:flex-none"
                    disabled={cannotOrder}
                    onClick={handleAddToCart}
                    icon={<ShoppingBag className="h-5 w-5" aria-hidden />}
                  >
                    {unavailable
                      ? "Unavailable"
                      : orderTypeBlocked
                        ? "Not for this order type"
                        : cartQuantity > 0
                          ? "Add more to basket"
                          : "Add to basket"}
                  </Button>
                </div>
                {cartQuantity > 0 && (
                  <div
                    className="mt-4 flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-sm"
                    style={{
                      background: "var(--info-bg)",
                      borderColor: "var(--info-border)",
                      color: "var(--info-text)",
                    }}
                  >
                    <span>
                      {cartQuantity} in your basket
                    </span>
                    <button
                      type="button"
                      onClick={() => removeFromCart(product.id)}
                      className="font-medium underline underline-offset-2"
                    >
                      Remove
                    </button>
                  </div>
                )}
              </div>
            </div>

            <ProductTrustStrip />
          </div>
        </div>

        <div className="mt-8 lg:mt-10 max-w-3xl">
          <ProductDetailsAccordion product={product} />
        </div>

        <ProductRecommendations
          excludeIds={excludeIds}
          limit={4}
          className="mt-10 lg:mt-14"
        />

        <div className="mt-10 lg:mt-12">
          <ProductReviewBlock productId={product.id} reviewsKey={reviewsKey} />
        </div>
      </div>

      <MobileProductActionBar
        priceDisplay={priceStr}
        promoNote={promo ? `${promo.pill} · ${promo.description}` : null}
        quantity={quantity}
        cartQuantity={cartQuantity}
        isAvailable={!cannotOrder}
        onQuantityChange={handleQuantityChange}
        onAddToCart={handleAddToCart}
        onRemoveFromBasket={() => removeFromCart(product.id)}
      />

      <SignInPopup
        isOpen={signInPopupVariant !== null}
        variant={signInPopupVariant ?? "wishlist"}
        onClose={() => setSignInPopupVariant(null)}
      />
    </div>
  );
}
