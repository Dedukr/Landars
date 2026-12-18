import React from "react";
import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/locales";
import { localizedAlternates } from "@/i18n/metadata";
import {
  Heart,
  Leaf,
  Star,
  Truck,
  ShieldCheck,
  MapPin,
  ChevronRight,
  Users,
  Award,
} from "lucide-react";
import { FoodHygieneRating } from "@/components/FoodHygieneRating";
import { ContactLink } from "@/components/ContactLink";

const supportPhone = process.env.NEXT_PUBLIC_SUPPORT_PHONE;
const whatsappDigits = supportPhone?.replace(/\D/g, "") ?? "";
const whatsappHref = whatsappDigits ? `https://wa.me/${whatsappDigits}` : null;

type Props = { params: Promise<{ locale: Locale }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "about.metadata" });
  return {
    title: t("title"),
    description: t("description"),
    alternates: localizedAlternates("/about/", locale),
  };
}

/** Text: `about.values.<key>.title` / `.description`. */
const values = [
  { key: "authenticity", icon: Leaf },
  { key: "quality", icon: ShieldCheck },
  { key: "family", icon: Heart },
  { key: "delivery", icon: Truck },
] as const;

/** Text: `about.stats.<key>.value` / `.label`. */
const stats = [
  { key: "products", icon: Star },
  { key: "delivery", icon: Truck },
  { key: "trusted", icon: Users },
  { key: "quality", icon: Award },
] as const;

export default async function AboutPage({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("about");
  return (
    <div style={{ background: "var(--background)" }}>
      {/* ── Hero ─────────────────────────────────────── */}
      <section
        className="relative overflow-hidden"
        style={{
          background:
            "linear-gradient(135deg, var(--sidebar-bg) 0%, var(--background) 70%)",
          borderBottom: "1px solid var(--sidebar-border)",
        }}
      >
        <div
          className="absolute -top-20 -right-20 w-80 h-80 rounded-full opacity-10 pointer-events-none"
          style={{ background: "var(--accent)" }}
        />
        <div className="relative max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-16 md:py-20">
          <div
            className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full text-xs font-semibold mb-4 border"
            style={{
              background: "var(--success-bg)",
              borderColor: "var(--success-border)",
              color: "var(--success-text)",
            }}
          >
            <MapPin className="w-3 h-3" />
            {t("badge")}
          </div>
          <h1
            className="text-4xl sm:text-5xl font-extrabold leading-tight tracking-tight mb-4"
            style={{ color: "var(--foreground)" }}
          >
            {t.rich("title", {
              accent: (chunks) => <span style={{ color: "var(--accent)" }}>{chunks}</span>,
            })}
          </h1>
          <p
            className="text-lg leading-relaxed max-w-2xl"
            style={{ color: "var(--muted-foreground)" }}
          >
            {t("intro")}
          </p>
          <div className="mt-4 flex justify-center">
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
        </div>
      </section>

      {/* ── Stats bar ────────────────────────────────── */}
      <section
        className="border-b"
        style={{
          background: "var(--card-bg)",
          borderColor: "var(--sidebar-border)",
        }}
      >
        <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="grid grid-cols-2 md:grid-cols-4 divide-x divide-y md:divide-y-0"
            style={{ borderColor: "var(--sidebar-border)" }}
          >
            {stats.map(({ key, icon: Icon }) => (
              <div key={key} className="flex flex-col items-center py-6 px-4 text-center">
                <Icon
                  className="w-6 h-6 mb-2"
                  style={{ color: "var(--accent)" }}
                />
                <span
                  className="text-2xl font-extrabold leading-none"
                  style={{ color: "var(--foreground)" }}
                >
                  {t(`stats.${key}.value`)}
                </span>
                <span
                  className="text-xs font-medium mt-1"
                  style={{ color: "var(--muted-foreground)" }}
                >
                  {t(`stats.${key}.label`)}
                </span>
              </div>
            ))}
          </div>
          <div className="flex justify-center px-4 pb-8 pt-4 sm:px-6 lg:px-8">
            <div className="w-full max-w-lg">
              <FoodHygieneRating fluid />
            </div>
          </div>
        </div>
      </section>

      <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-14 space-y-16">
        {/* ── Our Story ────────────────────────────────── */}
        <section className="grid md:grid-cols-2 gap-10 items-center">
          <div>
            <h2
              className="text-3xl font-bold mb-4"
              style={{ color: "var(--foreground)" }}
            >
              {t("story.title")}
            </h2>
            <p
              className="text-base leading-relaxed mb-4"
              style={{ color: "var(--muted-foreground)" }}
            >
              {t("story.p1")}
            </p>
            <p
              className="text-base leading-relaxed"
              style={{ color: "var(--muted-foreground)" }}
            >
              {t("story.p2")}
            </p>
          </div>
          <div
            className="rounded-2xl p-8 flex flex-col gap-4 border"
            style={{
              background: "var(--sidebar-bg)",
              borderColor: "var(--sidebar-border)",
            }}
          >
            <blockquote
              className="text-lg font-medium italic leading-relaxed"
              style={{ color: "var(--foreground)" }}
            >
              {t("story.quote")}
            </blockquote>
            <p
              className="text-sm font-semibold"
              style={{ color: "var(--accent)" }}
            >
              {t("story.signature")}
            </p>
          </div>
        </section>

        {/* ── Mission ────────────────────────────────── */}
        <section
          className="rounded-2xl p-8 md:p-10 border"
          style={{
            background: "var(--card-bg)",
            borderColor: "var(--sidebar-border)",
          }}
        >
          <div className="max-w-2xl">
            <h2
              className="text-3xl font-bold mb-4"
              style={{ color: "var(--foreground)" }}
            >
              {t("mission.title")}
            </h2>
            <p
              className="text-base leading-relaxed mb-4"
              style={{ color: "var(--muted-foreground)" }}
            >
              {t("mission.p1")}
            </p>
            <p
              className="text-base leading-relaxed"
              style={{ color: "var(--muted-foreground)" }}
            >
              {t("mission.p2")}
            </p>
          </div>
        </section>

        {/* ── Values ────────────────────────────────── */}
        <section>
          <h2
            className="text-3xl font-bold mb-2"
            style={{ color: "var(--foreground)" }}
          >
            {t("values.title")}
          </h2>
          <p
            className="text-base mb-8"
            style={{ color: "var(--muted-foreground)" }}
          >
            {t("values.subtitle")}
          </p>
          <div className="grid sm:grid-cols-2 gap-5">
            {values.map(({ key, icon: Icon }) => (
              <div
                key={key}
                className="flex gap-4 p-6 rounded-2xl border transition-shadow hover:shadow-md"
                style={{
                  background: "var(--card-bg)",
                  borderColor: "var(--sidebar-border)",
                  boxShadow: "var(--card-shadow)",
                }}
              >
                <div
                  className="flex-shrink-0 w-11 h-11 rounded-xl flex items-center justify-center"
                  style={{ background: "var(--sidebar-bg)" }}
                >
                  <Icon className="w-6 h-6" style={{ color: "var(--accent)" }} />
                </div>
                <div>
                  <h3
                    className="font-semibold text-base mb-1"
                    style={{ color: "var(--foreground)" }}
                  >
                    {t(`values.${key}.title`)}
                  </h3>
                  <p
                    className="text-sm leading-relaxed"
                    style={{ color: "var(--muted-foreground)" }}
                  >
                    {t(`values.${key}.description`)}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </section>

        {/* ── Quality Promise ────────────────────────── */}
        <section
          className="rounded-2xl p-8 md:p-10 border"
          style={{
            background: "var(--sidebar-bg)",
            borderColor: "var(--sidebar-border)",
          }}
        >
          <h2
            className="text-3xl font-bold mb-4"
            style={{ color: "var(--foreground)" }}
          >
            {t("promise.title")}
          </h2>
          <p
            className="text-base leading-relaxed mb-4"
            style={{ color: "var(--muted-foreground)" }}
          >
            {t("promise.p1")}
          </p>
          <p
            className="text-base leading-relaxed"
            style={{ color: "var(--muted-foreground)" }}
          >
            {t("promise.p2")}
          </p>
        </section>

        {/* ── CTA ────────────────────────────────────── */}
        <section className="text-center py-4">
          <h2
            className="text-2xl font-bold mb-3"
            style={{ color: "var(--foreground)" }}
          >
            {t("cta.title")}
          </h2>
          <p
            className="text-base mb-4"
            style={{ color: "var(--muted-foreground)" }}
          >
            {t("cta.text")}
          </p>
          {whatsappHref && (
            <p
              className="text-base mb-6"
              style={{ color: "var(--muted-foreground)" }}
            >
              {t.rich("cta.whatsapp", {
                whatsapp: (chunks) => (
                  <ContactLink href={whatsappHref} variant="inline">
                    {chunks}
                  </ContactLink>
                ),
              })}
            </p>
          )}
          {!whatsappHref && <div className="mb-6" />}
          <div className="flex flex-wrap justify-center gap-3">
            <Link
              href="/"
              className="inline-flex items-center gap-2 px-6 py-3 rounded-xl font-semibold text-sm shadow-md transition-all duration-200 hover:opacity-90"
              style={{
                background: "var(--btn-primary)",
                color: "white",
              }}
            >
              {t("cta.shop")}
              <ChevronRight className="w-4 h-4" />
            </Link>
            <Link
              href="/contact"
              className="inline-flex items-center gap-2 px-6 py-3 rounded-xl font-semibold text-sm border transition-all duration-200 hover:opacity-80"
              style={{
                borderColor: "var(--sidebar-border)",
                color: "var(--foreground)",
                background: "var(--card-bg)",
              }}
            >
              {t("cta.contact")}
            </Link>
          </div>
        </section>
      </div>
    </div>
  );
}
