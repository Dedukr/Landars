"use client";

import React from "react";
import { useTranslations } from "next-intl";
import { Link, usePathname } from "@/i18n/navigation";
import Image from "next/image";
import { MapPin, MessageCircle, Mail, Heart } from "lucide-react";
import { ContactLink } from "@/components/ContactLink";
import { getWhatsAppHref } from "@/lib/supportWhatsApp";
import { SUPPORT_EMAIL_FALLBACK } from "@/lib/supportEmail";
import SeasonFooterHorizon from "@/components/holiday/SeasonFooterHorizon";

const QUICK_LINKS = [
  { key: "shop", href: "/shop" },
  { key: "about", href: "/about" },
  { key: "contact", href: "/contact" },
  { key: "orders", href: "/orders" },
  { key: "wishlist", href: "/wishlist" },
] as const;

const ACCOUNT_LINKS = [
  { key: "profile", href: "/profile" },
  { key: "trackOrder", href: "/orders" },
  { key: "cart", href: "/cart" },
  { key: "checkout", href: "/checkout" },
] as const;

export default function Footer() {
  const t = useTranslations("footer");
  const pathname = usePathname();
  if (
    pathname === "/festival-menu" ||
    pathname?.startsWith("/festival-menu/") ||
    pathname === "/festival" ||
    pathname?.startsWith("/festival/")
  ) {
    return null;
  }

  const quickLinks = QUICK_LINKS.map((link) => ({
    name: t(`quickLinks.${link.key}`),
    href: link.href,
  }));
  const supportLinks = ACCOUNT_LINKS.map((link) => ({
    name: t(`account.${link.key}`),
    href: link.href,
  }));
  const supportEmail = process.env.NEXT_PUBLIC_SUPPORT_EMAIL || SUPPORT_EMAIL_FALLBACK;
  const whatsappHref = getWhatsAppHref();

  return (
    <>
    <SeasonFooterHorizon />
    <footer
      className="season-footer mt-auto border-t"
      style={{
        background: "var(--sidebar-bg)",
        borderColor: "var(--sidebar-border)",
        color: "var(--foreground)",
      }}
    >
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        {/* Main footer content */}
        <div className="py-12 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-8">
          {/* Brand column */}
          <div className="lg:col-span-1">
            <Link href="/" className="flex items-center gap-2 mb-4 group">
              <Image
                src="/landars_food_logo.svg"
                alt={t("logoAlt")}
                width={32}
                height={32}
                className="object-contain"
              />
              <span
                className="font-extrabold text-xl tracking-tight"
                style={{ color: "var(--primary)" }}
              >
                Landar&apos;s Food
              </span>
            </Link>
            <p
              className="text-sm leading-relaxed mb-4"
              style={{ color: "var(--muted-foreground)" }}
            >
              {t("tagline")}
            </p>
            {/* Trust badge */}
            <div
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium border"
              style={{
                background: "var(--success-bg)",
                borderColor: "var(--success-border)",
                color: "var(--success-text)",
              }}
            >
              <Heart className="w-3 h-3" />
              {t("familyBusiness")}
            </div>
          </div>

          {/* Quick Links */}
          <div>
            <h3
              className="font-semibold text-sm uppercase tracking-wider mb-4"
              style={{ color: "var(--foreground)" }}
            >
              {t("quickLinks.title")}
            </h3>
            <ul className="space-y-2.5">
              {quickLinks.map((link) => (
                <li key={link.name}>
                  <Link
                    href={link.href}
                    className="text-sm transition-colors hover:opacity-80"
                    style={{ color: "var(--muted-foreground)" }}
                  >
                    {link.name}
                  </Link>
                </li>
              ))}
            </ul>
          </div>

          {/* My Account */}
          <div>
            <h3
              className="font-semibold text-sm uppercase tracking-wider mb-4"
              style={{ color: "var(--foreground)" }}
            >
              {t("account.title")}
            </h3>
            <ul className="space-y-2.5">
              {supportLinks.map((link) => (
                <li key={link.name}>
                  <Link
                    href={link.href}
                    className="text-sm transition-colors hover:opacity-80"
                    style={{ color: "var(--muted-foreground)" }}
                  >
                    {link.name}
                  </Link>
                </li>
              ))}
            </ul>
          </div>

          {/* Contact */}
          <div>
            <h3
              className="font-semibold text-sm uppercase tracking-wider mb-4"
              style={{ color: "var(--foreground)" }}
            >
              {t("contact.title")}
            </h3>
            <ul className="space-y-3">
              {whatsappHref && (
                <li className="flex items-center gap-2.5">
                  <MessageCircle
                    className="w-4 h-4 flex-shrink-0"
                    style={{ color: "var(--accent)" }}
                  />
                  <ContactLink
                    href={whatsappHref}
                    variant="footer"
                    aria-label={t("contact.whatsappLabel")}
                  >
                    WhatsApp
                  </ContactLink>
                </li>
              )}
              <li className="flex items-center gap-2.5">
                <Mail
                  className="w-4 h-4 flex-shrink-0"
                  style={{ color: "var(--accent)" }}
                />
                <ContactLink href={`mailto:${supportEmail}`} variant="footer">
                  {supportEmail}
                </ContactLink>
              </li>
              <li className="flex items-start gap-2.5">
                <MapPin
                  className="w-4 h-4 mt-0.5 flex-shrink-0"
                  style={{ color: "var(--accent)" }}
                />
                <span className="text-sm" style={{ color: "var(--muted-foreground)" }}>
                  {t("contact.location")}
                </span>
              </li>
            </ul>
          </div>
        </div>

        {/* Bottom bar */}
        <div
          className="py-5 flex flex-col sm:flex-row items-center justify-between gap-3 border-t text-sm"
          style={{
            borderColor: "var(--sidebar-border)",
            color: "var(--muted-foreground)",
          }}
        >
          <p>
            {t("copyright", { year: String(new Date().getFullYear()) })}
          </p>
          <div className="flex items-center gap-4">
            <Link href="/about" className="hover:opacity-80 transition-opacity">
              {t("about")}
            </Link>
            <Link href="/contact" className="hover:opacity-80 transition-opacity">
              {t("contactLink")}
            </Link>
          </div>
        </div>
      </div>
    </footer>
    </>
  );
}
