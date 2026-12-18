"use client";
import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { ShoppingBag, ArrowRight } from "lucide-react";

export default function EmptyCartState() {
  const t = useTranslations("cart.empty");
  return (
    <div className="flex flex-col items-center justify-center py-16 px-4 text-center animate-fade-in-up">
      {/* Icon */}
      <div
        className="w-20 h-20 rounded-2xl flex items-center justify-center mb-6"
        style={{ background: "var(--sidebar-bg)" }}
        aria-hidden="true"
      >
        <ShoppingBag
          className="w-9 h-9"
          style={{ color: "var(--muted-foreground)" }}
        />
      </div>

      {/* Text */}
      <h2
        className="text-xl sm:text-2xl font-bold mb-2"
        style={{ color: "var(--foreground)" }}
      >
        {t("title")}
      </h2>
      <p
        className="text-sm sm:text-base mb-8 max-w-xs leading-relaxed"
        style={{ color: "var(--muted-foreground)" }}
      >
        {t("text")}
      </p>

      {/* Primary CTA */}
      <Link
        href="/shop"
        className="inline-flex items-center gap-2 px-6 py-3 rounded-xl font-semibold text-sm transition-all active:scale-[0.98] hover:opacity-90"
        style={{ background: "var(--btn-primary)", color: "white" }}
      >
        {t("goToShop")}
        <ArrowRight className="w-4 h-4" aria-hidden="true" />
      </Link>

      {/* Secondary CTA */}
      <Link
        href="/"
        className="mt-4 text-sm transition-colors hover:opacity-80"
        style={{ color: "var(--muted-foreground)" }}
      >
        {t("backHome")}
      </Link>
    </div>
  );
}
