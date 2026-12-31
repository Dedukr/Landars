/**
 * Courier quote picker — data from Django **shipment** app (`POST /api/shipping/options/`).
 */

import React, { useState } from "react";
import { useTranslations } from "next-intl";
import Image from "next/image";
import type { ShipmentQuoteOption } from "@/hooks/useShipmentQuoteOptions";
import { parseShipmentMethodName } from "@/lib/shipmentMethodDisplay";
import { useShipmentMethodText } from "@/hooks/useShipmentMethodText";
import LoadingSpinner from "./LoadingSpinner";

interface ShipmentQuoteOptionsProps {
  options: ShipmentQuoteOption[];
  selectedOptionId: number | null;
  onSelectOption: (optionId: number) => void;
  loading?: boolean;
  error?: string | null;
  /** Single option from API (weight-based); hide picker affordances */
  assignmentMode?: boolean;
}

function LogoImage({
  src,
  alt,
  fallbackText,
}: {
  src: string;
  alt: string;
  fallbackText: string;
}) {
  const [imageError, setImageError] = useState(false);

  if (imageError) {
    return (
      <div
        className="px-3 py-2 rounded text-xs font-medium"
        style={{
          background: "var(--sidebar-border)",
          color: "var(--foreground)",
        }}
      >
        {fallbackText}
      </div>
    );
  }

  return (
    <div className="w-24 h-16 bg-white rounded border border-gray-200 flex items-center justify-center p-2">
      <Image
        src={src}
        alt={alt}
        width={96}
        height={64}
        className="max-w-full max-h-full object-contain"
        onError={() => setImageError(true)}
      />
    </div>
  );
}

export default function ShipmentQuoteOptions({
  options,
  selectedOptionId,
  onSelectOption,
  loading = false,
  error = null,
  assignmentMode = false,
}: ShipmentQuoteOptionsProps) {
  const t = useTranslations("shipping.options");
  const methodHeadlineOf = useShipmentMethodText();
  if (loading) {
    return (
      <div
        className="rounded-lg shadow-sm p-6"
        style={{
          background: "var(--card-bg)",
          border: "1px solid var(--sidebar-border)",
        }}
      >
        <h2
          className="text-xl font-semibold mb-6"
          style={{ color: "var(--foreground)" }}
        >
          {t("title")}
        </h2>
        <div className="flex items-center justify-center py-8">
          <LoadingSpinner />
          <span className="ml-3" style={{ color: "var(--foreground)" }}>
            {t("loading")}
          </span>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div
        className="rounded-lg shadow-sm p-6"
        style={{
          background: "var(--card-bg)",
          border: "1px solid var(--sidebar-border)",
        }}
      >
        <h2
          className="text-xl font-semibold mb-6"
          style={{ color: "var(--foreground)" }}
        >
          {t("title")}
        </h2>
        <div
          className="p-4 rounded-md"
          style={{
            background: "var(--destructive-bg)",
            border: "1px solid var(--destructive-border)",
          }}
        >
          <p className="text-sm" style={{ color: "var(--destructive)" }}>
            {error}
          </p>
        </div>
      </div>
    );
  }

  if (options.length === 0) {
    return (
      <div
        className="rounded-lg shadow-sm p-6"
        style={{
          background: "var(--card-bg)",
          border: "1px solid var(--sidebar-border)",
        }}
      >
        <h2
          className="text-xl font-semibold mb-6"
          style={{ color: "var(--foreground)" }}
        >
          {t("title")}
        </h2>
        <div
          className="p-4 rounded-md"
          style={{
            background: "var(--info-bg)",
            border: "1px solid var(--info-border)",
          }}
        >
          <p className="text-sm" style={{ color: "var(--info-text)" }}>
            {t("addressNeeded")}
          </p>
        </div>
      </div>
    );
  }

  const formatDeliveryTime = (
    minDays?: number | null,
    maxDays?: number | null
  ) => {
    if (!minDays && !maxDays) return null;
    if (minDays === maxDays) return t("days", { count: minDays ?? 0 });
    if (minDays && maxDays)
      return t("dayRange", { min: String(minDays), max: String(maxDays) });
    if (minDays) return t("daysAtLeast", { min: String(minDays) });
    if (maxDays) return t("daysUpTo", { count: maxDays });
    return null;
  };

  const getCarrierDisplayName = (carrier: string) => {
    const carrierLower = carrier.toLowerCase();

    const nameMapping: Record<string, string> = {
      royal_mail: "Royal Mail",
      royal_mailv2: "Royal Mail",
      dpd: "DPD",
      dpd_gb: "DPD",
      evri: "Evri",
      hermes_c2c_gb: "Evri",
      ups: "UPS",
      dhl: "DHL",
      inpost_gb: "InPost",
      parcelforce: "Parcelforce",
    };

    return (
      nameMapping[carrierLower] ||
      carrier.replace(/_/g, " ").replace(/\b\w/g, (l) => l.toUpperCase())
    );
  };

  return (
    <div
      className="rounded-lg shadow-sm p-6"
      style={{
        background: "var(--card-bg)",
        border: "1px solid var(--sidebar-border)",
      }}
    >
      <h2
        className="text-xl font-semibold mb-6"
        style={{ color: "var(--foreground)" }}
      >
        {assignmentMode ? t("assignedTitle") : t("title")}
      </h2>

      <div className="space-y-3">
        {options.map((option) => {
          const isSelected = selectedOptionId === option.id;
          const deliveryTime = formatDeliveryTime(
            option.min_delivery_days,
            option.max_delivery_days
          );
          const carrierDisplayName = getCarrierDisplayName(option.carrier);
          const method = parseShipmentMethodName(option.name);
          const methodHeadline = methodHeadlineOf(method);
          const methodSubtitle = method.subtitle;
          const logoUrl = option.logo_url || "";

          return (
            <div
              key={option.id}
              onClick={
                assignmentMode
                  ? undefined
                  : () => onSelectOption(option.id)
              }
              className={
                assignmentMode
                  ? "rounded-lg p-4"
                  : "cursor-pointer rounded-lg p-4 transition-all"
              }
              style={{
                border: isSelected
                  ? "2px solid var(--primary)"
                  : "1px solid var(--sidebar-border)",
                background: isSelected
                  ? "var(--primary-bg)"
                  : "var(--background)",
              }}
            >
              <div className="flex items-start justify-between gap-4">
                <div className="flex items-start space-x-4 flex-1">
                  {!assignmentMode && (
                    <div className="flex items-center h-6 mt-1">
                      <div
                        className="w-5 h-5 rounded-full border-2 flex items-center justify-center"
                        style={{
                          borderColor: isSelected
                            ? "var(--btn-primary)"
                            : "var(--sidebar-border)",
                        }}
                      >
                        {isSelected && (
                          <div
                            className="w-3 h-3 rounded-full"
                            style={{ background: "var(--btn-primary)" }}
                          />
                        )}
                      </div>
                    </div>
                  )}

                  <div className="flex-shrink-0">
                    {logoUrl ? (
                      <LogoImage
                        src={logoUrl}
                        alt={t("logoAlt", { carrier: carrierDisplayName })}
                        fallbackText={carrierDisplayName}
                      />
                    ) : (
                      <div
                        className="px-3 py-2 rounded text-xs font-medium"
                        style={{
                          background: "var(--sidebar-border)",
                          color: "var(--foreground)",
                        }}
                      >
                        {carrierDisplayName}
                      </div>
                    )}
                  </div>

                  <div className="flex-1 min-w-0">
                    <h3
                      className="text-base font-semibold"
                      style={{
                        color: "var(--foreground)",
                      }}
                    >
                      {carrierDisplayName}
                    </h3>
                    {methodHeadline && (
                      <p
                        className="text-sm font-semibold mt-1"
                        style={{
                          color: "var(--foreground)",
                          opacity: 0.95,
                        }}
                      >
                        {methodHeadline}
                      </p>
                    )}
                    {methodSubtitle ? (
                      <p
                        className="text-sm mt-0.5"
                        style={{
                          color: "var(--foreground)",
                          opacity: 0.75,
                        }}
                      >
                        {methodSubtitle}
                      </p>
                    ) : !methodHeadline ? (
                      <p
                        className="text-sm mt-0.5"
                        style={{
                          color: "var(--foreground)",
                          opacity: 0.8,
                        }}
                      >
                        {option.name}
                      </p>
                    ) : null}

                    {deliveryTime && (
                      <p
                        className="text-xs mt-1 flex items-center"
                        style={{
                          color: "var(--foreground)",
                          opacity: 0.6,
                        }}
                      >
                        <span className="mr-1">🚚</span>
                        {t("deliveryTime", { time: deliveryTime })}
                      </p>
                    )}
                  </div>
                </div>

                <div className="flex flex-col items-end flex-shrink-0">
                  <span
                    className="font-bold text-xl"
                    style={{ color: "var(--foreground)" }}
                  >
                    £{parseFloat(option.price).toFixed(2)}
                  </span>
                  {option.currency !== "GBP" && (
                    <span
                      className="text-xs mt-0.5"
                      style={{
                        color: "var(--foreground)",
                        opacity: 0.5,
                      }}
                    >
                      {option.currency}
                    </span>
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {selectedOptionId && (
        <div
          className="mt-4 p-3 rounded-md"
          style={{
            background: "var(--success-bg)",
            border: "1px solid var(--success-border)",
          }}
        >
          <p className="text-sm" style={{ color: "var(--success-text)" }}>
            {assignmentMode ? t("assigned") : t("selected")}
          </p>
        </div>
      )}
    </div>
  );
}
