import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import type { Locale } from "@/i18n/locales";
import { localizedAlternates } from "@/i18n/metadata";

// Next types `params` with a plain string; the [locale] layout has already refused any
// other value, so the narrower type holds here (metadata only: the default export
// must accept Next's own props).
type MetadataProps = { params: Promise<{ locale: Locale }> };

export async function generateMetadata({ params }: MetadataProps): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "reviews.page.metadata" });
  return {
    title: t("title"),
    description: t("description"),
    alternates: localizedAlternates("/reviews/", locale),
  };
}

export default function ReviewsLayout({ children }: { children: React.ReactNode }) {
  return children;
}
