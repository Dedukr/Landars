"use client";

import { MapPin, Calendar, Package, MessageSquareText } from "lucide-react";
import { useTranslations } from "next-intl";
import { useLocaleTag } from "@/i18n/useLocaleTag";
import type { MarketplaceOrderDetail } from "@/lib/orderDetailTypes";
import { formatOrderDateLong } from "@/lib/orderFormat";
import { OrderSectionCard } from "./OrderSectionCard";
function formatStructuredAddress(order: MarketplaceOrderDetail): string | null {
  const a = order.address;
  if (a && (a.address_line || a.city || a.postal_code)) {
    const parts = [
      a.address_line,
      a.address_line2,
      a.city,
      a.postal_code,
    ].filter((p) => p && String(p).trim());
    if (parts.length) return parts.join(", ");
  }
  const flat = order.customer_address?.trim();
  return flat || null;
}

function formatBillingAddress(order: MarketplaceOrderDetail): string | null {
  const b = order.billing_address;
  if (!b) return null;
  const parts = [
    b.company_name,
    b.contact_name,
    b.address_line,
    b.address_line2,
    b.city,
    b.postal_code,
  ].filter((p) => p && String(p).trim());
  return parts.length ? parts.join(", ") : null;
}

export function DeliveryFulfillmentCard({ order }: { order: MarketplaceOrderDetail }) {
  const t = useTranslations("orderDetails");
  const localeTag = useLocaleTag();
  const address = formatStructuredAddress(order);
  const billingAddress = formatBillingAddress(order);
  const deliveryDate = order.delivery_date
    ? formatOrderDateLong(order.delivery_date, localeTag)
    : null;
  const deliveryOption = order.is_home_delivery
    ? t("header.homeDelivery")
    : t("header.post");
  const notes = order.notes?.trim();

  const holidayWindow =
    !deliveryDate && order.holiday_event?.delivery_window_label
      ? order.holiday_event.delivery_window_label
      : null;

  if (!address && !billingAddress && !deliveryDate && !notes && !holidayWindow) {
    return null;
  }

  return (
    <OrderSectionCard aria-labelledby="fulfillment-heading">
      <h2
        id="fulfillment-heading"
        className="mb-4 text-lg font-bold sm:text-xl"
        style={{ color: "var(--foreground)" }}
      >
        {t("fulfillment.title")}
      </h2>
      <div className="space-y-5">
        {address ? (
          <div className="flex gap-3">
            <MapPin
              className="mt-0.5 h-5 w-5 shrink-0"
              style={{ color: "var(--accent)" }}
              aria-hidden
            />
            <div>
              <p className="text-sm font-semibold" style={{ color: "var(--foreground)" }}>
                {order.is_home_delivery
                  ? t("fulfillment.deliveryAddress")
                  : t("fulfillment.addressOnOrder")}
              </p>
              <p
                className="mt-1 text-sm leading-relaxed"
                style={{ color: "var(--muted-foreground)" }}
              >
                {address}
              </p>
            </div>
          </div>
        ) : null}

        {billingAddress ? (
          <div className="flex gap-3">
            <MapPin
              className="mt-0.5 h-5 w-5 shrink-0"
              style={{ color: "var(--accent)" }}
              aria-hidden
            />
            <div>
              <p className="text-sm font-semibold" style={{ color: "var(--foreground)" }}>
                {order.bill_use_delivery_address
                  ? t("fulfillment.billingSameAsDelivery")
                  : t("fulfillment.billingAddress")}
              </p>
              <p
                className="mt-1 text-sm leading-relaxed"
                style={{ color: "var(--muted-foreground)" }}
              >
                {billingAddress}
              </p>
            </div>
          </div>
        ) : null}

        <div className="flex gap-3">
          <Package
            className="mt-0.5 h-5 w-5 shrink-0"
            style={{ color: "var(--accent)" }}
            aria-hidden
          />
          <div>
            <p className="text-sm font-semibold" style={{ color: "var(--foreground)" }}>
              {t("header.deliveryOption")}
            </p>
            <p className="mt-1 text-sm" style={{ color: "var(--muted-foreground)" }}>
              {deliveryOption}
            </p>
          </div>
        </div>

        {holidayWindow ? (
          <div className="flex gap-3">
            <Calendar
              className="mt-0.5 h-5 w-5 shrink-0"
              style={{ color: "var(--accent)" }}
              aria-hidden
            />
            <div>
              <p className="text-sm font-semibold" style={{ color: "var(--foreground)" }}>
                {order.holiday_event?.emoji}{" "}
                {t("fulfillment.holidayDelivery", { event: order.holiday_event?.name ?? "" })}
              </p>
              <p className="mt-1 text-sm" style={{ color: "var(--muted-foreground)" }}>
                {t("fulfillment.holidayWindow", { window: holidayWindow })}
              </p>
            </div>
          </div>
        ) : null}

        {deliveryDate ? (
          <div className="flex gap-3">
            <Calendar
              className="mt-0.5 h-5 w-5 shrink-0"
              style={{ color: "var(--accent)" }}
              aria-hidden
            />
            <div>
              <p className="text-sm font-semibold" style={{ color: "var(--foreground)" }}>
                {t("fulfillment.preferredDate")}
              </p>
              <p className="mt-1 text-sm" style={{ color: "var(--muted-foreground)" }}>
                {deliveryDate}
              </p>
            </div>
          </div>
        ) : null}

        {notes ? (
          <div className="flex gap-3">
            <MessageSquareText
              className="mt-0.5 h-5 w-5 shrink-0"
              style={{ color: "var(--accent)" }}
              aria-hidden
            />
            <div>
              <p className="text-sm font-semibold" style={{ color: "var(--foreground)" }}>
                {t("fulfillment.yourNote")}
              </p>
              <p
                className="mt-1 whitespace-pre-wrap text-sm leading-relaxed"
                style={{ color: "var(--muted-foreground)" }}
              >
                {notes}
              </p>
            </div>
          </div>
        ) : null}
      </div>
    </OrderSectionCard>
  );
}
