import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import type { Locale } from "@/i18n/locales";
import { localizedAlternates } from "@/i18n/metadata";
import { Suspense } from "react";
import ShopContent from "./_components/ShopContent";

type Props = { params: Promise<{ locale: Locale }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "shop.metadata" });
  return {
    title: t("title"),
    description: t("description"),
    alternates: localizedAlternates("/shop/", locale),
  };
}

function ShopSkeleton() {
  return (
    <div
      className="min-h-screen"
      style={{ background: "var(--background)" }}
    >
      <div
        className="border-b px-4 py-2.5 md:px-6 lg:px-8"
        style={{ borderColor: "var(--sidebar-border)" }}
      >
        <div className="flex flex-nowrap justify-center gap-2">
          <div
            className="h-7 w-48 shrink-0 rounded-full animate-pulse"
            style={{ background: "var(--sidebar-bg)" }}
          />
          <div
            className="h-7 w-52 shrink-0 rounded-full animate-pulse"
            style={{ background: "var(--sidebar-bg)" }}
          />
        </div>
      </div>
      <div className="space-y-8 p-4 md:p-6 md:ml-4">
        <div
          className="h-14 rounded-2xl animate-pulse max-w-3xl"
          style={{ background: "var(--card-bg)", border: "1px solid var(--sidebar-border)" }}
        />
        <div className="grid grid-cols-2 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3 sm:gap-6">
          {Array.from({ length: 8 }).map((_, i) => (
            <div
              key={i}
              className="rounded-xl sm:rounded-2xl border overflow-hidden animate-pulse min-h-0 sm:min-h-[22rem]"
              style={{
                borderColor: "var(--sidebar-border)",
                background: "var(--card-bg)",
              }}
            >
              <div className="aspect-square w-full" style={{ background: "var(--sidebar-bg)" }} />
              <div className="p-2.5 sm:p-4 space-y-2 sm:space-y-3">
                <div className="h-3 sm:h-4 rounded w-3/4" style={{ background: "var(--sidebar-bg)" }} />
                <div className="hidden sm:block h-3 rounded w-1/2" style={{ background: "var(--sidebar-bg)" }} />
                <div className="h-9 sm:h-8 rounded-lg w-full sm:w-24 sm:ml-auto" style={{ background: "var(--sidebar-bg)" }} />
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export default async function ShopPage({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  return (
    <Suspense fallback={<ShopSkeleton />}>
      <ShopContent />
    </Suspense>
  );
}
