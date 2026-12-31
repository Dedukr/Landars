import type { Metadata } from "next";
import type { ReactNode } from "react";
import { getTranslations } from "next-intl/server";
import type { Locale } from "@/i18n/locales";

// Next types `params` with a plain string; the [locale] layout has already refused any
// other value, so the narrower type holds here (metadata only: the default export
// must accept Next's own props).
type MetadataProps = { params: Promise<{ locale: Locale }> };

export async function generateMetadata({ params }: MetadataProps): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "wishlist.metadata" });
  return {
    title: t("title"),
    robots: { index: false, follow: true },
  };
}

export default function WishlistLayout({ children }: { children: ReactNode }) {
  return children;
}
