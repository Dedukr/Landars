"use client";

import { LifeBuoy } from "lucide-react";
import { useTranslations } from "next-intl";
import { ContactLink } from "@/components/ContactLink";
import { OrderSectionCard } from "./OrderSectionCard";

export function OrderSupportCard() {
  const t = useTranslations("orderDetails.support");
  const phone = process.env.NEXT_PUBLIC_SUPPORT_PHONE ?? "";
  const digits = phone.replace(/\D/g, "");
  const whatsAppUrl = digits ? `https://api.whatsapp.com/send?phone=${digits}` : null;

  return (
    <OrderSectionCard>
      <div className="flex gap-3">
        <LifeBuoy
          className="mt-0.5 h-5 w-5 shrink-0"
          style={{ color: "var(--accent)" }}
          aria-hidden
        />
        <div>
          <p className="text-sm font-semibold" style={{ color: "var(--foreground)" }}>
            {t("title")}
          </p>
          <p className="mt-1 text-sm leading-relaxed" style={{ color: "var(--muted-foreground)" }}>
            {t.rich("text", {
              whatsapp: (chunks) =>
                whatsAppUrl ? (
                  <ContactLink href={whatsAppUrl} variant="inline">
                    {chunks}
                  </ContactLink>
                ) : (
                  <span className="font-semibold" style={{ color: "var(--foreground)" }}>
                    {chunks}
                  </span>
                ),
            })}
          </p>
        </div>
      </div>
    </OrderSectionCard>
  );
}
