import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import type { Locale } from "@/i18n/locales";
import { localizedAlternates } from "@/i18n/metadata";
import HomeHero from "@/components/home/HomeHero";
import HowItWorksSection from "@/components/home/HowItWorksSection";
import CategoryGrid from "@/components/home/CategoryGrid";
import ProductPreviewSection from "@/components/home/ProductPreviewSection";
import TrustBenefitsSection from "@/components/home/TrustBenefitsSection";
import HomeCTASection from "@/components/home/HomeCTASection";
import SectionSeparator from "@/components/home/SectionSeparator";

type Props = { params: Promise<{ locale: Locale }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "home.metadata" });
  return {
    title: t("title"),
    description: t("description"),
    alternates: localizedAlternates("/", locale),
  };
}

export default async function HomePage({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("home.sections");
  return (
    <div style={{ background: "var(--background)" }}>
      <HomeHero />

      <CategoryGrid />

      <ProductPreviewSection
        title={t("popularTitle")}
        subtitle={t("popularSubtitle")}
        sort="sales_desc"
        limit={8}
        offset={0}
        background="subtle"
      />

      <ProductPreviewSection
        title={t("freshTitle")}
        subtitle={t("freshSubtitle")}
        sort="created_at_desc"
        limit={8}
        offset={0}
        background="transparent"
      />

      <SectionSeparator />

      <HowItWorksSection />

      <TrustBenefitsSection />

      <HomeCTASection />
    </div>
  );
}
