"use client";

import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { AlertTriangle } from "lucide-react";
import { Button } from "@/components/ui/Button";

interface OrdersErrorStateProps {
  onRetry?: () => void;
}

export default function OrdersErrorState({ onRetry }: OrdersErrorStateProps) {
  const t = useTranslations("orders.error");
  return (
    <div
      className="mx-auto max-w-lg rounded-2xl border px-5 py-10 text-center sm:px-8 sm:py-12"
      role="alert"
      style={{
        background: "var(--card-bg)",
        borderColor: "var(--sidebar-border)",
        boxShadow: "var(--card-shadow)",
      }}
    >
      <div
        className="mx-auto mb-4 inline-flex h-14 w-14 items-center justify-center rounded-full"
        style={{ background: "var(--sidebar-bg)" }}
      >
        <AlertTriangle
          className="h-7 w-7"
          style={{ color: "var(--destructive)" }}
          aria-hidden
        />
      </div>
      <h2
        className="mb-2 text-lg font-bold sm:text-xl"
        style={{ color: "var(--foreground)" }}
      >
        {t("title")}
      </h2>
      <p
        className="mb-6 text-sm leading-relaxed"
        style={{ color: "var(--muted-foreground)" }}
      >
        {t("text")}
      </p>
      <div className="flex flex-col justify-center gap-3 sm:flex-row">
        {onRetry ? (
          <Button type="button" variant="primary" size="lg" onClick={onRetry} className="w-full sm:w-auto">
            {t("tryAgain")}
          </Button>
        ) : null}
        <Button variant="outline" size="lg" className="w-full sm:w-auto" asChild>
          <Link href="/shop">{t("backToShop")}</Link>
        </Button>
      </div>
    </div>
  );
}
