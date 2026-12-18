"use client";
import React, { useState } from "react";
import { useTranslations } from "next-intl";
import { Link, useRouter } from "@/i18n/navigation";
import Image from "next/image";
import { Search, ChevronRight, Truck, Leaf, Star, ShieldCheck, Award } from "lucide-react";
import OfferPills from "@/components/offers/OfferPills";
import HeroProductPreview from "./HeroProductPreview";
import Snowfall from "@/components/holiday/Snowfall";
import HolidayHeroBanner from "@/components/holiday/HolidayHeroBanner";

const TRUST_ITEMS = [
  { icon: Truck, key: "delivery" },
  { icon: Leaf, key: "fresh" },
  { icon: Star, key: "range" },
  { icon: ShieldCheck, key: "families" },
] as const;

export default function HomeHero() {
  const t = useTranslations("home.hero");
  const trustItems = TRUST_ITEMS.map(({ icon, key }) => ({ icon, label: t(`trust.${key}`) }));
  const router = useRouter();
  const [query, setQuery] = useState("");

  function handleSearch(e: React.FormEvent) {
    e.preventDefault();
    if (query.trim()) {
      router.push(`/shop?q=${encodeURIComponent(query.trim())}`);
    } else {
      router.push("/shop");
    }
  }

  return (
    <section
      className="relative overflow-hidden"
      style={{
        background:
          "linear-gradient(135deg, var(--sidebar-bg) 0%, var(--background) 55%, var(--sidebar-bg) 100%)",
        borderBottom: "1px solid var(--sidebar-border)",
      }}
    >
      {/* Decorative circles */}
      <div
        className="absolute -top-32 -right-32 w-[500px] h-[500px] rounded-full opacity-10 pointer-events-none"
        style={{ background: "var(--accent)" }}
      />
      <div
        className="absolute -bottom-20 -left-20 w-72 h-72 rounded-full opacity-[0.08] pointer-events-none"
        style={{ background: "var(--primary)" }}
      />
      <Snowfall />

      {/* ── Main hero content ─────────────────────────────── */}
      <div className="relative max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-12 sm:py-16 md:py-22 lg:py-28">
        {/* Top heading — mobile: full width, centered, fluid single line */}
        <div className="mb-4 sm:mb-5 w-full @container lg:hidden">
          <div
            className="flex w-full max-w-full items-center justify-center gap-1.5 px-3 py-1.5 rounded-full font-semibold border whitespace-nowrap text-[clamp(0.35rem,2.85cqi,1.875rem)]"
            style={{
              background: "var(--success-bg)",
              borderColor: "var(--success-border)",
              color: "var(--success-text)",
            }}
          >
            <span className="w-1.5 h-1.5 shrink-0 rounded-full bg-current animate-pulse" />
            {t("badge")}
            <span className="w-1.5 h-1.5 shrink-0 rounded-full bg-current animate-pulse" />
          </div>
        </div>

        {/* Top heading — desktop: left-aligned badge row */}
        <div className="mb-4 sm:mb-5 hidden lg:flex flex-wrap items-center gap-2 min-w-0">
          <div
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-[11px] font-semibold border leading-tight"
            style={{
              background: "var(--success-bg)",
              borderColor: "var(--success-border)",
              color: "var(--success-text)",
            }}
          >
            <span className="w-1.5 h-1.5 shrink-0 rounded-full bg-current animate-pulse" />
            {t("badge")}
            <span className="w-1.5 h-1.5 shrink-0 rounded-full bg-current animate-pulse" />
          </div>

          <span
            className="inline-flex shrink-0 items-center gap-1 rounded-full border px-3 py-1.5 text-xs font-semibold"
            style={{
              background: "var(--success-bg)",
              borderColor: "var(--success-border)",
              color: "var(--success-text)",
            }}
          >
            <Award className="h-4 w-4 shrink-0" strokeWidth={2.25} aria-hidden />
            {t("experience")}
          </span>
        </div>

        <HolidayHeroBanner className="mb-5 sm:mb-6" />
        <OfferPills className="mb-5 justify-center sm:mb-6 lg:justify-start" />

        {/* Two-column layout: content left, product cards right (desktop) */}
        <div className="flex items-center justify-between gap-10 xl:gap-16">
          {/* Left column */}
          <div className="flex-1 min-w-0">
            {/* Headline + logo */}
            <div className="flex items-center justify-between gap-4 sm:gap-6 mb-4 sm:mb-5 min-w-0">
              <h1
                className="min-w-0 flex-1 text-4xl sm:text-5xl lg:text-6xl font-extrabold leading-[1.1] tracking-tight"
                style={{ color: "var(--foreground)" }}
              >
                {t.rich("headlineTop", {
                  accent: (chunks) => <span style={{ color: "var(--accent)" }}>{chunks}</span>,
                })}
                <br />
                <span className="text-3xl sm:text-4xl lg:text-5xl font-bold opacity-75">
                  {t("headlineBottom")}
                </span>
              </h1>
              <Image
                src="/landars_food_logo.svg"
                alt=""
                width={320}
                height={320}
                priority
                aria-hidden
                className="shrink-0 w-auto object-contain h-[8rem] lg:h-[12rem]"
              />
            </div>

            {/* Subtitle */}
            <div className="mb-7 sm:mb-8 max-w-2xl">
              <p
                className="block w-full text-base sm:text-lg font-semibold leading-snug"
                style={{ color: "var(--foreground)" }}
              >
                {t("subtitle")}
              </p>
            </div>

            {/* Search bar */}
            <form onSubmit={handleSearch} className="mb-6 sm:mb-7">
              <div className="flex gap-2 max-w-lg">
                <div className="relative flex-1">
                  <Search
                    className="absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4"
                    style={{ color: "var(--muted-foreground)" }}
                  />
                  <input
                    type="text"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    placeholder={t("searchPlaceholder")}
                    className="w-full pl-10 pr-4 py-3 rounded-xl text-sm border outline-none transition-colors"
                    style={{
                      background: "var(--card-bg)",
                      color: "var(--foreground)",
                      borderColor: "var(--sidebar-border)",
                    }}
                    aria-label={t("searchLabel")}
                  />
                </div>
                <button
                  type="submit"
                  className="px-5 py-3 rounded-xl text-sm font-semibold transition-all duration-200 hover:opacity-90 shadow-sm flex-shrink-0"
                  style={{ background: "var(--btn-primary)", color: "var(--btn-primary-fg)" }}
                >
                  {t("search")}
                </button>
              </div>
            </form>

            {/* CTA buttons */}
            <div className="flex flex-wrap gap-3">
              <Link
                href="/shop"
                className="inline-flex items-center gap-2 px-5 sm:px-6 py-3 rounded-xl font-semibold text-sm shadow-md transition-all duration-200 hover:opacity-90 hover:shadow-lg active:scale-[0.98]"
                style={{ background: "var(--btn-primary)", color: "var(--btn-primary-fg)" }}
              >
                {t("browseAll")}
                <ChevronRight className="w-4 h-4" />
              </Link>
              <a
                href="#how-it-works"
                className="inline-flex items-center gap-2 px-5 sm:px-6 py-3 rounded-xl font-semibold text-sm border transition-all duration-200 hover:opacity-80"
                style={{
                  borderColor: "var(--sidebar-border)",
                  color: "var(--foreground)",
                  background: "var(--card-bg)",
                }}
              >
                {t("howItWorks")}
              </a>
            </div>
          </div>

          {/* Right column — product preview (desktop only, graceful no-op if API down) */}
          <HeroProductPreview />
        </div>
      </div>

      {/* ── Trust bar (tablet/desktop only) ──────────────── */}
      <div
        className="hidden md:block border-t"
        style={{ borderColor: "var(--sidebar-border)" }}
      >
        <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8">
          <div
            className="grid grid-cols-4 divide-x"
            style={{ borderColor: "var(--sidebar-border)" }}
          >
            {trustItems.map(({ icon: Icon, label }) => (
              <div
                key={label}
                className="flex items-center gap-3 px-4 sm:px-5 py-4 md:py-5"
              >
                <div
                  className="flex-shrink-0 w-9 h-9 rounded-lg flex items-center justify-center"
                  style={{ background: "var(--sidebar-bg)" }}
                >
                  <Icon
                    className="w-5 h-5"
                    style={{ color: "var(--accent)" }}
                  />
                </div>
                <span
                  className="text-sm font-medium"
                  style={{ color: "var(--foreground)" }}
                >
                  {label}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
