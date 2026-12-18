"use client";

import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { AlertTriangle } from "lucide-react";
import { Button } from "@/components/ui/Button";

interface WishlistErrorStateProps {
  onRetry?: () => void;
}

export default function WishlistErrorState({ onRetry }: WishlistErrorStateProps) {
  const t = useTranslations("wishlist.error");
  return (
    <div
      className="rounded-2xl border px-5 py-10 sm:px-8 sm:py-12 text-center max-w-lg mx-auto"
      role="alert"
      style={{
        background: "var(--card-bg)",
        borderColor: "var(--sidebar-border)",
        boxShadow: "var(--card-shadow)",
      }}
    >
      <div
        className="inline-flex items-center justify-center w-14 h-14 rounded-full mb-4"
        style={{ background: "var(--sidebar-bg)" }}
      >
        <AlertTriangle
          className="w-7 h-7"
          style={{ color: "var(--destructive)" }}
          aria-hidden="true"
        />
      </div>
      <h2 className="text-lg sm:text-xl font-bold mb-2" style={{ color: "var(--foreground)" }}>
        {t("title")}
      </h2>
      <p className="text-sm leading-relaxed mb-6" style={{ color: "var(--muted-foreground)" }}>
        {t("text")}
      </p>
      <div className="flex flex-col sm:flex-row gap-3 justify-center">
        {onRetry && (
          <Button type="button" variant="primary" size="lg" onClick={onRetry} className="w-full sm:w-auto">
            {t("tryAgain")}
          </Button>
        )}
        <Button variant="outline" size="lg" className="w-full sm:w-auto" asChild>
          <Link href="/shop">{t("backToShop")}</Link>
        </Button>
      </div>
    </div>
  );
}
