"use client";

import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { PackageX } from "lucide-react";
import { cn } from "@/lib/utils";

const linkPrimary =
  "inline-flex min-h-[48px] w-full items-center justify-center rounded-lg bg-[var(--btn-primary)] px-4 py-2 text-sm font-semibold text-[var(--btn-primary-fg)] shadow-sm transition-all hover:bg-[var(--btn-primary-hover)] focus:outline-none focus:ring-2 focus:ring-[var(--btn-primary)] focus:ring-offset-2 focus:ring-offset-[var(--card-bg)] sm:w-auto";

const linkOutline =
  "inline-flex min-h-[48px] w-full items-center justify-center rounded-lg border-2 border-[var(--btn-primary)] px-4 py-2 text-sm font-semibold text-[var(--btn-primary)] transition-all hover:bg-[var(--btn-primary)] hover:text-[var(--btn-primary-fg)] focus:outline-none focus:ring-2 focus:ring-[var(--btn-primary)] focus:ring-offset-2 focus:ring-offset-[var(--card-bg)] sm:w-auto";

export function OrderDetailsNotFoundState() {
  const t = useTranslations("orderDetails");
  return (
    <div
      className="flex min-h-screen flex-col items-center justify-center px-4 pb-28 pt-12"
      style={{ background: "var(--background)" }}
    >
      <div
        className="w-full max-w-md rounded-2xl border p-6 text-center sm:p-8"
        style={{
          background: "var(--card-bg)",
          borderColor: "var(--sidebar-border)",
          boxShadow: "var(--card-shadow)",
        }}
      >
        <div
          className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-full"
          style={{ background: "var(--sidebar-bg)" }}
        >
          <PackageX
            className="h-7 w-7"
            style={{ color: "var(--muted-foreground)" }}
            aria-hidden
          />
        </div>
        <h1 className="text-xl font-bold" style={{ color: "var(--foreground)" }}>
          {t("notFound.title")}
        </h1>
        <p
          className="mt-2 text-sm leading-relaxed"
          style={{ color: "var(--muted-foreground)" }}
        >
          {t("notFound.text")}
        </p>
        <div className="mt-6 flex flex-col gap-3 sm:flex-row sm:justify-center">
          <Link href="/shop" className={cn(linkPrimary)}>
            {t("common.backToShop")}
          </Link>
          <Link href="/orders" className={cn(linkOutline)}>
            {t("common.myOrders")}
          </Link>
        </div>
      </div>
    </div>
  );
}
