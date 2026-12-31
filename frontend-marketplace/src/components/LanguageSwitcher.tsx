"use client";

import { useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { useParams } from "next/navigation";
import { Check, ChevronDown, Globe } from "lucide-react";
import { getPathname, usePathname } from "@/i18n/navigation";
import {
  LOCALES,
  LOCALE_NATIVE_NAMES,
  LOCALE_SHORT_LABELS,
  type Locale,
} from "@/i18n/locales";

const ONE_YEAR_SECONDS = 60 * 60 * 24 * 365;

/**
 * Open the same page in another language.
 *
 * The choice is stored in the NEXT_LOCALE cookie for a year, so an address without a
 * language (/shop, a bookmark, an old email link) opens in it later. The page is loaded
 * afresh rather than swapped in place: the cart, wishlist and holiday banners hold text
 * the API wrote in the previous language, and a reload brings all of it back in the new
 * one at once.
 */
function openIn(locale: Locale, pathname: string) {
  document.cookie = `NEXT_LOCALE=${locale}; path=/; max-age=${ONE_YEAR_SECONDS}; samesite=lax`;
  const target = getPathname({ href: pathname, locale });
  window.location.assign(`${target}${window.location.search}${window.location.hash}`);
}

type Props = {
  /** "menu": compact button with a dropdown (header). "list": full-width rows (mobile menu). */
  variant?: "menu" | "list";
  onChosen?: () => void;
};

export default function LanguageSwitcher({ variant = "menu", onChosen }: Props) {
  const t = useTranslations("language");
  const current = useLocale() as Locale;
  const pathname = usePathname();
  const params = useParams<{ locale?: string }>();
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent | TouchEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("touchstart", close);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("touchstart", close);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  // Staff pages (admin panel, festival) are English only and have no language in the address.
  if (!params?.locale) return null;

  const choose = (locale: Locale) => {
    setOpen(false);
    onChosen?.();
    if (locale !== current) openIn(locale, pathname);
  };

  if (variant === "list") {
    return (
      <div role="group" aria-label={t("label")} className="flex gap-2 px-3 py-2">
        {LOCALES.map((locale) => {
          const active = locale === current;
          return (
            <button
              key={locale}
              type="button"
              lang={locale}
              onClick={() => choose(locale)}
              aria-pressed={active}
              className={`flex-1 rounded-lg border px-2 py-2 text-sm transition-colors ${
                active ? "font-semibold" : "font-medium"
              }`}
              // Gold marks the choice (border); the text stays dark, as gold text on a
              // light background is too faint to read.
              style={{
                borderColor: active ? "var(--btn-primary)" : "var(--sidebar-border)",
                color: "var(--foreground)",
                background: active ? "var(--info-bg)" : "transparent",
              }}
            >
              {LOCALE_NATIVE_NAMES[locale]}
            </button>
          );
        })}
      </div>
    );
  }

  return (
    <div className="relative" ref={rootRef}>
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={t("change", { language: LOCALE_NATIVE_NAMES[current] })}
        className="flex items-center gap-1 rounded-lg px-2 py-2 text-sm font-medium transition-all duration-200 hover:opacity-80"
        style={{ color: "var(--foreground)" }}
      >
        <Globe className="h-4 w-4" aria-hidden />
        <span>{LOCALE_SHORT_LABELS[current]}</span>
        <ChevronDown
          className={`h-3.5 w-3.5 transition-transform duration-200 ${open ? "rotate-180" : ""}`}
          style={{ color: "var(--muted-foreground)" }}
          aria-hidden
        />
      </button>

      {open && (
        <ul
          role="listbox"
          // Opt out of the global sort-list highlight (gold pill), which would hide the
          // accent-coloured current language.
          data-own-style
          aria-label={t("label")}
          className="absolute right-0 z-[60] mt-2 w-44 overflow-hidden rounded-xl py-1 shadow-xl animate-fade-in"
          style={{
            background: "var(--card-bg)",
            border: "1px solid var(--sidebar-border)",
            boxShadow: "var(--card-shadow)",
          }}
        >
          {LOCALES.map((locale) => {
            const active = locale === current;
            return (
              <li key={locale} role="option" aria-selected={active}>
                <button
                  type="button"
                  lang={locale}
                  onClick={() => choose(locale)}
                  className={`flex w-full items-center justify-between gap-3 px-4 py-2.5 text-sm transition-colors hover:opacity-80 ${
                    active ? "font-semibold" : ""
                  }`}
                  style={{ color: "var(--foreground)" }}
                >
                  <span>{LOCALE_NATIVE_NAMES[locale]}</span>
                  {active && (
                    <Check className="h-4 w-4" style={{ color: "var(--btn-primary)" }} aria-hidden />
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
