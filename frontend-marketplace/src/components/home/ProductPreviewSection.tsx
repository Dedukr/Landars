"use client";
import React, { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { ChevronRight, Package } from "lucide-react";
import HomeProductCard from "./HomeProductCard";
import { scopeProductsQueryString } from "@/utils/catalogScope";
import { useSeason } from "@/contexts/SeasonContext";
import ShelfSection from "@/components/home/ShelfSection";
import { fetchJsonCached } from "@/lib/jsonCache";

interface Product {
  id: number;
  name: string;
  description?: string | null;
  price: string;
  image_url?: string | null;
  images?: Array<string | { image_url: string }>;
  primary_image?: string | null;
  categories?: string[];
  stock_quantity?: number;
  sold_quantity?: number;
  sold_orders_count?: number;
}

interface PaginatedResponse {
  results: Product[];
  count: number;
}

interface ProductPreviewSectionProps {
  title: string;
  subtitle?: string;
  /** Sort query param sent to /api/products/. Default "name_asc". */
  sort?: string;
  limit?: number;
  /** Pagination offset into the sorted catalogue (e.g. second “popular” band). */
  offset?: number;
  /** When true, render nothing if the fetch returns zero products (e.g. offset past catalogue end). */
  hideWhenEmpty?: boolean;
  /** Background style: "default" = var(--background), "subtle" = var(--sidebar-bg), "transparent" = none */
  background?: "default" | "subtle" | "transparent";
  className?: string;
}

export default function ProductPreviewSection({
  title,
  subtitle,
  sort = "name_asc",
  limit = 8,
  offset = 0,
  hideWhenEmpty = false,
  background = "default",
  className = "",
}: ProductPreviewSectionProps) {
  const t = useTranslations("home.previewSection");
  const [products, setProducts] = useState<Product[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const { occasion } = useSeason();
  const occasionId = occasion?.id ?? null;

  useEffect(() => {
    const qs = scopeProductsQueryString(
      new URLSearchParams({
        limit: String(limit),
        offset: String(offset),
        sort,
        collapse_variants: "1",
      }).toString(),
      occasionId
    );
    const controller = new AbortController();
    fetchJsonCached<PaginatedResponse | Product[]>(`/api/products/?${qs}`, {
      signal: controller.signal,
    })
      .then((data) => {
        const results = Array.isArray(data) ? data : data.results ?? [];
        setProducts(results.slice(0, limit));
        setLoading(false);
      })
      .catch(() => {
        if (controller.signal.aborted) return;
        setError(true);
        setLoading(false);
      });
    return () => controller.abort();
  }, [limit, offset, sort, occasionId]);

  if (hideWhenEmpty && !loading && !error && products.length === 0) {
    return null;
  }

  return (
    <ShelfSection
      title={title}
      subtitle={subtitle}
      background={background}
      className={className}
      seeAllHref="/shop"
      seeAllLabel={t("seeAll")}
    >
        {/* Loading skeleton */}
        {loading && (
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-5">
            {Array.from({ length: limit > 8 ? 8 : limit }).map((_, i) => (
              <div
                key={i}
                className="rounded-2xl animate-pulse"
                style={{
                  height: "260px",
                  background: "var(--card-bg)",
                  border: "1px solid var(--sidebar-border)",
                }}
              />
            ))}
          </div>
        )}

        {/* Error state */}
        {!loading && error && (
          <div className="text-center py-12">
            <div
              className="w-14 h-14 rounded-full flex items-center justify-center mx-auto mb-3"
              style={{ background: "var(--sidebar-bg)" }}
            >
              <Package
                className="w-7 h-7"
                style={{ color: "var(--muted-foreground)" }}
              />
            </div>
            <p
              className="text-sm"
              style={{ color: "var(--muted-foreground)" }}
            >
              {t.rich("unavailable", {
                link: (chunks) => (
                  <Link href="/shop" className="underline" style={{ color: "var(--accent)" }}>
                    {chunks}
                  </Link>
                ),
              })}
            </p>
          </div>
        )}

        {/* Empty state */}
        {!loading && !error && products.length === 0 && (
          <div className="text-center py-12">
            <p className="text-sm" style={{ color: "var(--muted-foreground)" }}>
              {t.rich("empty", {
                link: (chunks) => (
                  <Link href="/shop" className="underline" style={{ color: "var(--accent)" }}>
                    {chunks}
                  </Link>
                ),
              })}
            </p>
          </div>
        )}

        {/* Product grid */}
        {!loading && !error && products.length > 0 && (
          <>
            {/* Mobile: horizontal scroll; desktop: grid */}
            <div className="overflow-x-auto -mx-4 px-4 sm:-mx-6 sm:px-6 lg:mx-0 lg:px-0 pb-2">
              <div className="flex gap-4 lg:grid lg:grid-cols-4 w-max lg:w-auto">
                {products.map((product) => (
                  <HomeProductCard
                    key={product.id}
                    product={product}
                    className="flex-shrink-0 w-44 sm:w-52 lg:w-auto"
                  />
                ))}
              </div>
            </div>

            {/* Mobile "see all" */}
            <div className="mt-6 text-center sm:hidden">
              <Link
                href="/shop"
                className="inline-flex items-center gap-1.5 text-sm font-medium"
                style={{ color: "var(--accent)" }}
              >
                {t("seeAllProducts")}
                <ChevronRight className="w-4 h-4" />
              </Link>
            </div>
          </>
        )}
    </ShelfSection>
  );
}
