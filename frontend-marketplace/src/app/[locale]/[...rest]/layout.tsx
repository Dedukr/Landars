import type { Metadata } from "next";
import type { ReactNode } from "react";
import { getTranslations } from "next-intl/server";
import type { Locale } from "@/i18n/locales";

// Next types `params` with a plain string; the [locale] layout has already refused any
// other value, so the narrower type holds here (metadata only).
type MetadataProps = { params: Promise<{ locale: Locale }> };

/**
 * The tab title of the "page not found" page, in the page's language. The 404 status
 * (and with it Next's own "noindex") comes from the middleware.
 */
export async function generateMetadata({ params }: MetadataProps): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "notFound" });
  return { title: t("title") };
}

export default function UnknownPageLayout({ children }: { children: ReactNode }) {
  return children;
}
