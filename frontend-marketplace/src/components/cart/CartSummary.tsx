"use client";
import React, { memo } from "react";
import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import SubtotalDisplay from "./SubtotalDisplay";
import TotalDisplay from "./TotalDisplay";
import DiscountDisplay from "./DiscountDisplay";
import PromoDiscountDisplay from "./PromoDiscountDisplay";
import DeliveryFeeDisplay from "./DeliveryFeeDisplay";
import HolidayFeeDisplay from "./HolidayFeeDisplay";
import type { HolidayEvent } from "@/lib/holidayApi";
import {
  ClipboardList,
  Truck,
  Package,
  ChevronRight,
  Info,
  AlertTriangle,
} from "lucide-react";
import type { DeliveryFeeCalculation } from "@/utils/deliveryFeeCalculator";
import {
  FREE_HOME_DELIVERY_THRESHOLD,
  HOME_DELIVERY_FEE,
} from "@/utils/deliveryFeeCalculator";

interface CartSummaryProps {
  subtotal: number;
  discount: number;
  promoDiscount?: number;
  promoFreeUnits?: number;
  promoUnitsToNextFree?: number;
  promoLabel?: string | null;
  holidayEvent?: HolidayEvent | null;
  holidayPercent?: number;
  holidayFee?: number;
  total: number;
  totalItems: number;
  deliveryCalculation: DeliveryFeeCalculation;
  onClearCart: () => void;
}

const CartSummary = memo<CartSummaryProps>(
  ({
    subtotal,
    discount,
    promoDiscount = 0,
    promoFreeUnits = 0,
    promoUnitsToNextFree = 0,
    promoLabel,
    holidayEvent = null,
    holidayPercent = 0,
    holidayFee = 0,
    total,
    totalItems,
    deliveryCalculation,
    onClearCart,
  }) => {
    const t = useTranslations("cart");
    const {
      allPostDelivery,
      qualifiesForFreeHomeDelivery,
      deliveryFee,
      dependsOnCourier,
      overweight,
      totalWeight,
      reason,
    } = deliveryCalculation;
    const reasoning =
      "values" in reason
        ? t(`deliveryReason.${reason.key}`, reason.values)
        : t(`deliveryReason.${reason.key}`);

    const amountToFreeHomeDelivery =
      FREE_HOME_DELIVERY_THRESHOLD - subtotal;

    const spendMoreForFreeDelivery =
      !allPostDelivery &&
      !qualifiesForFreeHomeDelivery &&
      amountToFreeHomeDelivery > 0
        ? amountToFreeHomeDelivery.toFixed(2)
        : null;

    const isHoliday = Boolean(holidayEvent) && holidayPercent > 0;

    return (
      <div
        className={`rounded-2xl overflow-hidden${
          isHoliday ? ` season-ribbon season-ribbon--${holidayEvent?.theme}` : ""
        }`}
        style={{
          background: "var(--card-bg)",
          border: "1px solid var(--sidebar-border)",
          boxShadow: "var(--card-shadow)",
        }}
      >
        {/* Header */}
        <div
          className="flex items-center gap-2 px-5 py-4"
          style={{ borderBottom: "1px solid var(--sidebar-border)" }}
        >
          <ClipboardList
            className="w-4 h-4 shrink-0"
            style={{ color: "var(--accent)" }}
            aria-hidden="true"
          />
          <h2
            className="text-sm font-semibold"
            style={{ color: "var(--foreground)" }}
          >
            {isHoliday
              ? t("summary.holidayTitle", { event: holidayEvent?.name ?? "" })
              : t("summary.title")}
          </h2>
        </div>

        <div className="p-5 space-y-4">
          {allPostDelivery ? (
            <>
              {/* Post delivery info — only when every item qualifies */}
              <div
                className="flex items-start gap-3 p-3 rounded-xl"
                style={{
                  background: "var(--info-bg)",
                  border: "1px solid var(--info-border)",
                }}
              >
                <Package
                  className="w-4 h-4 shrink-0 mt-0.5"
                  style={{ color: "var(--info-text)" }}
                  aria-hidden="true"
                />
                <div>
                  <p
                    className="text-xs font-semibold"
                    style={{ color: "var(--info-text)" }}
                  >
                    {t("summary.postTitle")}
                  </p>
                  <p
                    className="text-xs mt-0.5 leading-relaxed"
                    style={{ color: "var(--info-text)", opacity: 0.85 }}
                  >
                    {t("summary.postText")}
                  </p>
                  {totalWeight > 0 && (
                    <p
                      className="text-xs mt-1"
                      style={{ color: "var(--info-text)", opacity: 0.75 }}
                    >
                      {t("summary.parcelWeight", { weight: totalWeight.toFixed(1) })}
                    </p>
                  )}
                </div>
              </div>

              <div
                className="flex items-start gap-2.5 p-3 rounded-xl"
                style={{
                  background: "var(--info-bg)",
                  border: "1px solid var(--info-border)",
                }}
              >
                <AlertTriangle
                  className="w-4 h-4 shrink-0 mt-0.5"
                  style={{ color: "var(--info-text)" }}
                  aria-hidden="true"
                />
                <p
                  className="text-xs leading-relaxed"
                  style={{ color: "var(--info-text)", opacity: 0.85 }}
                >
                  {t("summary.chilledWarning")}
                </p>
              </div>
            </>
          ) : (
            <>
              <div
                className="flex items-start gap-3 p-3 rounded-xl"
                style={{
                  background: "var(--info-bg)",
                  border: "1px solid var(--info-border)",
                }}
              >
                <Truck
                  className="w-4 h-4 shrink-0 mt-0.5"
                  style={{ color: "var(--info-text)" }}
                  aria-hidden="true"
                />
                <div>
                  <p
                    className="text-xs font-semibold"
                    style={{ color: "var(--info-text)" }}
                  >
                    {t("summary.homeTitle")}
                  </p>
                  <p
                    className="text-xs mt-0.5 leading-relaxed whitespace-pre-line"
                    style={{ color: "var(--info-text)", opacity: 0.85 }}
                  >
                    {t("summary.homeText", {
                      fee: `£${HOME_DELIVERY_FEE}`,
                      threshold: `£${FREE_HOME_DELIVERY_THRESHOLD}`,
                    })}
                  </p>
                </div>
              </div>

              {spendMoreForFreeDelivery ? (
                <div
                  className="flex items-start gap-2.5 p-3 rounded-xl"
                  style={{
                    background: "var(--info-bg)",
                    border: "1px solid var(--info-border)",
                  }}
                >
                  <Info
                    className="w-4 h-4 shrink-0 mt-0.5"
                    style={{ color: "var(--info-text)" }}
                    aria-hidden="true"
                  />
                  <p
                    className="text-xs leading-relaxed"
                    style={{ color: "var(--info-text)" }}
                  >
                    {t.rich("summary.spendMore", {
                      amount: `£${spendMoreForFreeDelivery}`,
                      threshold: `£${FREE_HOME_DELIVERY_THRESHOLD}`,
                      strong: (chunks) => <span className="font-semibold">{chunks}</span>,
                    })}
                  </p>
                </div>
              ) : null}
            </>
          )}

          {/* Price breakdown */}
          <div className="space-y-2.5">
            <SubtotalDisplay subtotal={subtotal} />
            <HolidayFeeDisplay
              event={holidayEvent}
              percent={holidayPercent}
              amount={holidayFee}
            />
            <DiscountDisplay discount={discount} />
            <PromoDiscountDisplay
              promoDiscount={promoDiscount}
              freeUnits={promoFreeUnits}
              unitsToNextFree={promoUnitsToNextFree}
              label={promoLabel}
            />
            <DeliveryFeeDisplay
              deliveryFee={deliveryFee}
              isFree={!allPostDelivery && qualifiesForFreeHomeDelivery}
              highlightFree={!allPostDelivery && qualifiesForFreeHomeDelivery}
              dependsOnCourier={allPostDelivery && dependsOnCourier}
              overweight={overweight}
              reasoning={reasoning}
              hasSausages={allPostDelivery}
              weight={totalWeight}
            />
            <TotalDisplay total={total} />
          </div>

          {allPostDelivery && dependsOnCourier && !overweight ? (
            <p
              className="text-xs leading-relaxed"
              style={{ color: "var(--muted-foreground)" }}
            >
              {t("summary.postConfirmedAtCheckout")}
            </p>
          ) : null}

          {/* Separator */}
          <div style={{ borderTop: "1px solid var(--sidebar-border)" }} />

          {/* Actions */}
          <div className="space-y-2.5">
            <Link
              href="/checkout"
              className="flex items-center justify-center gap-2 w-full py-3 px-5 rounded-xl font-semibold text-sm transition-all active:scale-[0.98]"
              style={{ background: "var(--btn-primary)", color: "white" }}
              aria-label={t("summary.reviewLabel", { count: totalItems })}
            >
              {t("summary.review")}
              <ChevronRight className="w-4 h-4" aria-hidden="true" />
            </Link>

            <Link
              href="/shop"
              className="flex items-center justify-center w-full py-2.5 px-5 rounded-xl text-sm font-medium transition-colors hover:opacity-80"
              style={{
                border: "1px solid var(--sidebar-border)",
                color: "var(--foreground)",
              }}
            >
              {t("summary.continueShopping")}
            </Link>

            <button
              onClick={onClearCart}
              className="w-full py-2.5 px-5 rounded-xl text-sm font-medium transition-opacity hover:opacity-70"
              style={{ color: "var(--destructive)" }}
              aria-label={t("summary.clearLabel")}
            >
              {t("summary.clear")}
            </button>
          </div>

          {/* Trust strip */}
          <div
            className="flex items-center gap-2 pt-1"
            style={{ borderTop: "1px solid var(--sidebar-border)" }}
          >
            <p
              className="text-xs leading-relaxed"
              style={{ color: "var(--muted-foreground)" }}
            >
              {t("summary.trust")}
            </p>
          </div>
        </div>
      </div>
    );
  }
);

CartSummary.displayName = "CartSummary";
export default CartSummary;
