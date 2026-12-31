"use client";

import { Ornament } from "@/components/holiday/SeasonArt";

import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { ArrowLeft, Heart, ShoppingBag } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/utils";

export interface WishlistHeroProps {
  /**
   * Count of products **shown in the list below** (must match the grid).
   * Use `filteredAndSortedProducts.length` on the main wishlist view.
   */
  itemCount: number;
  /**
   * Total product ids on the wishlist (from context). Optional context for copy when
   * `itemCount` is lower (filters) or zero while saves still exist (e.g. load error).
   */
  savedTotalCount?: number;
  /** While product rows are loading — count badge is hidden to avoid mismatch. */
  isLoading?: boolean;
  /** Product detail fetch failed for all rows — badge hidden; `savedTotalCount` can inform copy. */
  hasError?: boolean;
  className?: string;
}

/**
 * Premium marketplace-style wishlist header (mobile-first).
 * Uses CSS theme variables only — no hardcoded palette.
 */
export default function WishlistHero({
  itemCount,
  savedTotalCount,
  isLoading = false,
  hasError = false,
  className,
}: WishlistHeroProps) {
  const t = useTranslations("wishlist.hero");
  const showCountBadge = !isLoading && itemCount > 0;
  const countLabel = t("count", { count: itemCount });

  const savedTotal = savedTotalCount ?? itemCount;

  return (
    <header className={cn("mb-6 sm:mb-8", className)}>
      <section
        className="relative overflow-hidden rounded-2xl border shadow-sm sm:rounded-3xl"
        style={{
          background: "var(--card-bg)",
          borderColor: "var(--sidebar-border)",
          boxShadow: "var(--card-shadow)",
        }}
        aria-labelledby="wishlist-hero-title"
        aria-busy={isLoading}
      >
        {/* Warm accent wash — food-marketplace feel, theme-safe */}
        <div
          className="pointer-events-none absolute inset-0 opacity-[0.12]"
          style={{
            background:
              "linear-gradient(135deg, color-mix(in srgb, var(--accent) 35%, transparent) 0%, transparent 42%, color-mix(in srgb, var(--primary) 8%, transparent) 100%)",
          }}
          aria-hidden
        />

        <div className="relative px-4 py-5 sm:px-6 sm:py-6 lg:px-8 lg:py-8">
          <div className="flex flex-col gap-6 lg:grid lg:grid-cols-12 lg:items-center lg:gap-8">
            {/* Main column */}
            <div className="min-w-0 lg:col-span-8">
              {/* Compact shop exit — mobile-first */}
              <Link
                href="/shop"
                className="mb-3 inline-flex min-h-[44px] items-center gap-1.5 text-sm font-semibold transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--card-bg)] rounded-md -ml-1 px-1"
                style={{ color: "var(--primary)" }}
              >
                <ArrowLeft className="h-4 w-4 shrink-0" aria-hidden />
                <span className="sm:hidden">{t("shop")}</span>
                <span className="hidden sm:inline">{t("backToShop")}</span>
              </Link>

              <div className="flex flex-wrap items-start gap-3 gap-y-2">
                <h1
                  id="wishlist-hero-title"
                  className="text-2xl font-bold leading-tight tracking-tight sm:text-3xl lg:text-[1.75rem] lg:leading-snug"
                  style={{ color: "var(--foreground)" }}
                >
                  {t("title")}
                </h1>
                {showCountBadge && (
                  <span
                    className="inline-flex shrink-0 items-center rounded-full border px-2.5 py-1 text-xs font-semibold tabular-nums sm:text-sm"
                    style={{
                      background: "var(--sidebar-bg)",
                      borderColor: "var(--sidebar-border)",
                      color: "var(--foreground)",
                    }}
                  >
                    {countLabel}
                  </span>
                )}
              </div>
              <Ornament className="season-flourish" />

              <p
                className="mt-2 max-w-2xl text-sm leading-relaxed sm:text-[0.9375rem]"
                style={{ color: "var(--muted-foreground)" }}
              >
                {t("intro")}
              </p>

              {hasError && (
                <p
                  className="mt-2 max-w-2xl text-sm font-medium"
                  style={{ color: "var(--muted-foreground)" }}
                  role="status"
                >
                  {t("loadError")}
                </p>
              )}

              <div className="mt-5">
                <Button variant="primary" size="md" className="w-full min-h-[48px] sm:w-auto sm:min-w-[11rem]" asChild>
                  <Link href="/shop" className="inline-flex items-center justify-center gap-2">
                    <ShoppingBag className="h-4 w-4 shrink-0" aria-hidden />
                    {t("browse")}
                  </Link>
                </Button>
              </div>
            </div>

            {/* Desktop accent card — decorative + brand, no fake data */}
            <div
              className="hidden lg:col-span-4 lg:flex lg:flex-col lg:items-center lg:justify-center lg:rounded-2xl lg:border lg:px-5 lg:py-6"
              style={{
                background: "var(--sidebar-bg)",
                borderColor: "var(--sidebar-border)",
              }}
            >
              <div
                className="mb-3 flex h-14 w-14 items-center justify-center rounded-2xl border"
                style={{
                  background: "var(--card-bg)",
                  borderColor: "var(--sidebar-border)",
                  color: "var(--accent)",
                }}
              >
                <Heart className="h-7 w-7" strokeWidth={2} aria-hidden />
              </div>
              <p className="text-center text-sm font-semibold" style={{ color: "var(--foreground)" }}>
                {t("savedForLater")}
              </p>
              <p className="mt-1 text-center text-xs leading-relaxed" style={{ color: "var(--muted-foreground)" }}>
                {t(
                  hasError && savedTotal > 0
                    ? "notes.error"
                    : itemCount > 0
                      ? "notes.ready"
                      : isLoading && savedTotal > 0
                        ? "notes.loading"
                        : itemCount === 0 && savedTotal > 0 && !hasError && !isLoading
                          ? "notes.filtered"
                          : "notes.empty"
                )}
              </p>
            </div>
          </div>
        </div>
      </section>
    </header>
  );
}
