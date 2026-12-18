import type { Metadata, Viewport } from "next";
import { notFound } from "next/navigation";
import { hasLocale, NextIntlClientProvider } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import "../globals.css";
import "../season.css";
import "../occasion.css";
import SiteShell from "@/components/SiteShell";
import { routing } from "@/i18n/routing";
import { LOCALE_TAGS, type Locale } from "@/i18n/locales";
import { siteOrigin, TITLE_TEMPLATE } from "@/i18n/metadata";

type Props = {
  children: React.ReactNode;
  params: Promise<{ locale: string }>;
};

export function generateStaticParams() {
  return routing.locales.map((locale) => ({ locale }));
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "metadata" });
  return {
    metadataBase: siteOrigin(),
    title: { default: t("defaultTitle"), template: TITLE_TEMPLATE },
    description: t("description"),
    icons: { icon: "/landars_food_logo.svg" },
    // No `alternates` here: child pages inherit metadata they do not set, and a canonical
    // of "/" would mark every page without its own (cart, sign-in, ...) as a copy of the
    // home page. Indexable pages set their own (home, shop, product, about, ...).
    openGraph: { locale: LOCALE_TAGS[locale].replace("-", "_"), siteName: "Landar's Food" },
  };
}

export const viewport: Viewport = {
  themeColor: "#faf4e8",
  colorScheme: "light",
};

export default async function LocaleLayout({ children, params }: Props) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  setRequestLocale(locale as Locale);

  return (
    <html lang={locale} className="overflow-x-hidden">
      <body className="antialiased flex flex-col min-h-screen overflow-x-hidden">
        <NextIntlClientProvider>
          <SiteShell>{children}</SiteShell>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
