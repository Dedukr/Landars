import React from "react";
import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import type { Locale } from "@/i18n/locales";
import { localizedAlternates } from "@/i18n/metadata";
import { Mail, MessageCircle, MapPin } from "lucide-react";
import ContactForm from "@/components/ContactForm";
import { ContactLink } from "@/components/ContactLink";
import { getWhatsAppHref } from "@/lib/supportWhatsApp";
import { SUPPORT_EMAIL_FALLBACK } from "@/lib/supportEmail";

type Props = { params: Promise<{ locale: Locale }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "contact.metadata" });
  return {
    title: t("title"),
    description: t("description"),
    alternates: localizedAlternates("/contact/", locale),
  };
}

const supportEmail = process.env.NEXT_PUBLIC_SUPPORT_EMAIL || SUPPORT_EMAIL_FALLBACK;
const whatsappHref = getWhatsAppHref();

type ContactDetail = {
  key: "whatsapp" | "email" | "location";
  icon: typeof Mail;
  /** Shown as is; null shows `contact.location.value`. */
  value: string | null;
  href: string | null;
};

/** Title and description: `contact.<key>.title` / `.description`. */
const contactDetails: ContactDetail[] = [
  ...(whatsappHref
    ? [{ key: "whatsapp", icon: MessageCircle, value: "WhatsApp", href: whatsappHref } as const]
    : []),
  { key: "email", icon: Mail, value: supportEmail, href: `mailto:${supportEmail}` },
  { key: "location", icon: MapPin, value: null, href: null },
];

export default async function ContactPage({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("contact");
  return (
    <div style={{ background: "var(--background)" }}>
      {/* ── Hero ─────────────────────────────────────── */}
      <section
        className="border-b"
        style={{
          background:
            "linear-gradient(135deg, var(--sidebar-bg) 0%, var(--background) 70%)",
          borderColor: "var(--sidebar-border)",
        }}
      >
        <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-14">
          <h1
            className="text-4xl sm:text-5xl font-extrabold leading-tight tracking-tight mb-3"
            style={{ color: "var(--foreground)" }}
          >
            {t.rich("title", {
              accent: (chunks) => <span style={{ color: "var(--accent)" }}>{chunks}</span>,
            })}
          </h1>
          <p
            className="text-base sm:text-lg max-w-xl leading-relaxed"
            style={{ color: "var(--muted-foreground)" }}
          >
            {t("intro")}
          </p>
        </div>
      </section>

      <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-12">
        <div className="grid lg:grid-cols-5 gap-8 lg:gap-12">
          {/* ── Contact info ──────────────────────────── */}
          <div className="lg:col-span-2 space-y-4">
            <h2
              className="text-xl font-semibold mb-5"
              style={{ color: "var(--foreground)" }}
            >
              {t("getInTouch")}
            </h2>
            {contactDetails.map(({ key, icon: Icon, value, href }) => (
              <div
                key={key}
                className="flex gap-4 p-4 rounded-xl border"
                style={{
                  background: "var(--card-bg)",
                  borderColor: "var(--sidebar-border)",
                  boxShadow: "var(--card-shadow)",
                }}
              >
                <div
                  className="flex-shrink-0 w-10 h-10 rounded-lg flex items-center justify-center mt-0.5"
                  style={{ background: "var(--sidebar-bg)" }}
                >
                  <Icon
                    className="w-5 h-5"
                    style={{ color: "var(--accent)" }}
                  />
                </div>
                <div>
                  <p
                    className="text-xs font-semibold uppercase tracking-wide mb-0.5"
                    style={{ color: "var(--muted-foreground)" }}
                  >
                    {t(`${key}.title`)}
                  </p>
                  {href ? (
                    <ContactLink href={href} variant="card">
                      {value ?? t("location.value")}
                    </ContactLink>
                  ) : (
                    <p
                      className="text-sm font-medium whitespace-pre-line"
                      style={{ color: "var(--foreground)" }}
                    >
                      {value ?? t("location.value")}
                    </p>
                  )}
                  <p
                    className="text-xs mt-0.5"
                    style={{ color: "var(--muted-foreground)" }}
                  >
                    {t(`${key}.description`)}
                  </p>
                </div>
              </div>
            ))}

            {/* Order help note */}
            <div
              className="p-4 rounded-xl border"
              style={{
                background: "var(--info-bg)",
                borderColor: "var(--info-border)",
              }}
            >
              <p className="text-sm" style={{ color: "var(--info-text)" }}>
                {t.rich("orderNote", { strong: (chunks) => <strong>{chunks}</strong> })}
              </p>
            </div>
          </div>

          {/* ── Contact form (client component) ────────── */}
          <div className="lg:col-span-3">
            <div
              className="rounded-2xl border p-6 md:p-8"
              style={{
                background: "var(--card-bg)",
                borderColor: "var(--sidebar-border)",
                boxShadow: "var(--card-shadow)",
              }}
            >
              <ContactForm />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
