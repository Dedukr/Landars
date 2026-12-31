import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import type { Locale } from "@/i18n/locales";

// Next types `params` with a plain string; the [locale] layout has already refused any
// other value, so the narrower type holds here (metadata only: the default export
// must accept Next's own props).
type MetadataProps = { params: Promise<{ id: string; locale: Locale }> };

export async function generateMetadata({ params }: MetadataProps): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "orderDetails.metadata" });
  return {
    title: t("title"),
    robots: { index: false, follow: false },
  };
}

export default function OrderDetailLayout({ children }: { children: React.ReactNode }) {
  return children;
}
