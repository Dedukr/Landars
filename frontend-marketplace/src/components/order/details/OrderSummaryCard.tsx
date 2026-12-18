"use client";

import { useTranslations } from "next-intl";
import { formatGbpPrice } from "@/lib/formatPrice";
import { usePromoText } from "@/hooks/usePromoText";
import type { MarketplaceOrderDetail, OrderDetailItem } from "@/lib/orderDetailTypes";
import { OrderSectionCard } from "./OrderSectionCard";
import { Button } from "@/components/ui/Button";
import { Receipt } from "lucide-react";

function computeSubtotalFallback(items: OrderDetailItem[]): number | null {
  let sum = 0;
  let n = 0;
  for (const item of items) {
    const raw =
      item.total_price ?? item.get_total_price ?? null;
    if (raw == null || String(raw).trim() === "") continue;
    const v = parseFloat(String(raw));
    if (Number.isFinite(v)) {
      sum += v;
      n += 1;
    }
  }
  return n > 0 ? sum : null;
}

function PriceRow({
  label,
  value,
  emphasize,
}: {
  label: string;
  value: string | null;
  emphasize?: "success";
}) {
  if (value == null) return null;
  return (
    <div className="flex min-h-[40px] items-center justify-between gap-3 text-sm">
      <span
        style={{
          color:
            emphasize === "success" ? "var(--success-text)" : "var(--muted-foreground)",
        }}
      >
        {label}
      </span>
      <span
        className="tabular-nums font-medium"
        style={{
          color:
            emphasize === "success" ? "var(--success-text)" : "var(--foreground)",
        }}
      >
        {value}
      </span>
    </div>
  );
}

export function OrderSummaryCard({
  order,
  onViewAllOrders,
}: {
  order: MarketplaceOrderDetail;
  onViewAllOrders: () => void;
}) {
  const t = useTranslations("orderDetails.summary");
  const promoText = usePromoText();
  const subFromApi = formatGbpPrice(order.sum_price);
  const fallbackNum = computeSubtotalFallback(order.items || []);
  const subtotal =
    subFromApi ??
    (fallbackNum != null ? formatGbpPrice(fallbackNum) : null);

  const deliveryNum = parseFloat(String(order.delivery_fee ?? "0"));
  const deliveryFormatted =
    Number.isFinite(deliveryNum) && deliveryNum === 0
      ? t("free")
      : formatGbpPrice(order.delivery_fee);

  const discountNum = parseFloat(String(order.discount ?? "0"));
  const showDiscount = Number.isFinite(discountNum) && discountNum > 0;
  const discountFormatted = showDiscount
    ? `−£${discountNum.toFixed(2)}`
    : null;

  const promoNum = parseFloat(String(order.promo_discount ?? "0"));
  const showPromo = Number.isFinite(promoNum) && promoNum > 0;
  const promoFreeUnits = Number(order.promo_free_units ?? 0);
  const promoFormatted = showPromo ? `−£${promoNum.toFixed(2)}` : null;
  const promoLabel = promoText.row(promoFreeUnits, order.promo_label);

  const holidayNum = parseFloat(String(order.holiday_fee_amount ?? "0"));
  const holidayPercent = parseFloat(String(order.holiday_fee ?? "0"));
  const showHoliday =
    Number.isFinite(holidayNum) && holidayNum > 0 && holidayPercent > 0;
  const holidayLabel = order.holiday_event
    ? `${order.holiday_event.emoji} ${t("holidayRate", {
        event: order.holiday_event.name,
        percent: String(holidayPercent),
      })}`
    : t("holidayRateGeneric", { percent: String(holidayPercent) });

  const totalFormatted = formatGbpPrice(order.total_price);

  return (
    <OrderSectionCard aria-labelledby="order-summary-heading">
      <div className="mb-4 flex items-center gap-2">
        <Receipt
          className="h-5 w-5 shrink-0"
          style={{ color: "var(--accent)" }}
          aria-hidden
        />
        <h2
          id="order-summary-heading"
          className="text-lg font-bold sm:text-xl"
          style={{ color: "var(--foreground)" }}
        >
          {t("title")}
        </h2>
      </div>

      <div className="space-y-1">
        <PriceRow
          label={t("subtotal", { count: Number(order.total_items) || 0 })}
          value={subtotal}
        />
        {showHoliday ? (
          <PriceRow label={holidayLabel} value={`+£${holidayNum.toFixed(2)}`} />
        ) : null}
        <PriceRow label={t("delivery")} value={deliveryFormatted} />
        {showDiscount ? (
          <PriceRow label={t("discount")} value={discountFormatted} emphasize="success" />
        ) : null}
        {showPromo ? (
          <PriceRow label={promoLabel} value={promoFormatted} emphasize="success" />
        ) : null}
      </div>

      <div
        className="mt-4 border-t pt-4"
        style={{ borderColor: "var(--sidebar-border)" }}
      >
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-base font-semibold" style={{ color: "var(--foreground)" }}>
            {t("total")}
          </span>
          <span
            className="text-2xl font-bold tabular-nums"
            style={{ color: "var(--foreground)" }}
          >
            {totalFormatted ?? "—"}
          </span>
        </div>
      </div>

      <div className="mt-6 space-y-3">
        <Button
          type="button"
          variant="outline"
          size="lg"
          fullWidth
          onClick={onViewAllOrders}
        >
          {t("viewAllOrders")}
        </Button>
        {order.invoice_link ? (
          <Button
            type="button"
            variant="success"
            size="lg"
            fullWidth
            onClick={() => {
              window.open(order.invoice_link, "_blank", "noopener,noreferrer");
            }}
          >
            {t("downloadInvoice")}
          </Button>
        ) : null}
      </div>
    </OrderSectionCard>
  );
}
