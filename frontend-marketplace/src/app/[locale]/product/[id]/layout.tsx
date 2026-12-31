import type { Metadata } from "next";
import type { ReactNode } from "react";
import { getTranslations } from "next-intl/server";
import { collectProductImageUrls } from "@/components/product/collectProductImageUrls";
import { fetchProductForServer } from "@/lib/serverProduct";
import type { Locale } from "@/i18n/locales";
import { localizedAlternates } from "@/i18n/metadata";

function trimDescription(raw: unknown): string | null {
  if (raw == null) return null;
  const s = String(raw).trim();
  if (!s) return null;
  return s.length > 160 ? `${s.slice(0, 157)}…` : s;
}

function isAbsoluteUrl(url: string): boolean {
  return /^https?:\/\//i.test(url);
}

type LayoutProps = {
  children: ReactNode;
  params: Promise<{ id: string; locale: Locale }>;
};

export async function generateMetadata({ params }: LayoutProps): Promise<Metadata> {
  const { id, locale } = await params;
  const t = await getTranslations({ locale, namespace: "product.metadata" });
  const { product } = await fetchProductForServer(id, locale);

  if (!product?.name) {
    return {
      title: t("fallbackTitle"),
      description: t("fallbackDescription"),
    };
  }

  const desc =
    trimDescription(product.description) ?? t("description", { name: product.name });

  const imageUrls = collectProductImageUrls(product);
  const primaryImage = imageUrls[0];
  const ogImages =
    primaryImage && isAbsoluteUrl(primaryImage)
      ? [{ url: primaryImage, alt: product.name }]
      : undefined;

  return {
    title: product.name,
    description: desc,
    alternates: localizedAlternates(`/product/${product.slug ?? id}/`, locale),
    openGraph: {
      title: product.name,
      description: desc,
      type: "website",
      ...(ogImages ? { images: ogImages } : {}),
    },
    twitter: {
      card: ogImages ? "summary_large_image" : "summary",
      title: product.name,
      description: desc,
      ...(primaryImage && isAbsoluteUrl(primaryImage) ? { images: [primaryImage] } : {}),
    },
  };
}

export default function ProductDetailLayout({ children }: { children: ReactNode }) {
  return children;
}
