"use client";

import React, { useState } from "react";
import { useTranslations } from "next-intl";
import { localizeHref } from "@/i18n/siteLanguage";
import { formatGbpPrice } from "@/lib/formatPrice";
import {
  PaymentElement,
  useStripe,
  useElements,
} from "@stripe/react-stripe-js";
import { Button } from "@/components/ui/Button";

interface StripePaymentFormProps {
  onPaymentSuccess: (paymentIntent: {
    id: string;
    status: string;
    amount: number;
    currency: string;
  }) => void;
  onPaymentError: (error: string) => void;
  totalAmount: number;
  isProcessing?: boolean;
  billingDetails?: {
    name?: string;
    email?: string;
    phone?: string;
    address?: {
      line1?: string;
      line2?: string;
      city?: string;
      postal_code?: string;
      country?: string;
    };
  };
  onValidationRequired?: () => boolean;
}

export default function StripePaymentForm({
  onPaymentSuccess,
  onPaymentError,
  totalAmount,
  isProcessing = false,
  billingDetails,
  onValidationRequired,
}: StripePaymentFormProps) {
  const t = useTranslations("payment");
  const stripe = useStripe();
  const elements = useElements();
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();

    if (!stripe || !elements) {
      return;
    }

    // Validate checkout (address / courier quote where required) before payment
    if (onValidationRequired && !onValidationRequired()) {
      setError(t("completeFields"));
      return;
    }

    setIsLoading(true);
    setError(null);

    try {
      const { error: stripeError, paymentIntent } = await stripe.confirmPayment(
        {
          elements,
          confirmParams: {
            // Keep the customer's language after a redirect-based method (Klarna, Clearpay).
            return_url: `${window.location.origin}${localizeHref("/orders")}`,
          },
          redirect: "if_required",
        }
      );

      if (stripeError) {
        // Stripe's message is in the card form's language (see StripeProvider).
        const message = stripeError.message || t("failed");
        setError(message);
        onPaymentError(message);
      } else if (paymentIntent && paymentIntent.status === "succeeded") {
        onPaymentSuccess(paymentIntent);
      } else {
        setError(t("notCompleted"));
        onPaymentError(t("notCompleted"));
      }
    } catch (err) {
      console.error("Payment error:", err);
      const errorMessage = t("unexpected");
      setError(errorMessage);
      onPaymentError(errorMessage);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      {/* Payment Method */}
      <div>
        <h3
          className="text-lg font-medium mb-4"
          style={{ color: "var(--foreground)" }}
        >
          {t("method")}
        </h3>
        <PaymentElement
          options={{
            layout: "tabs",
            paymentMethodOrder: ["card", "klarna", "afterpay_clearpay"],
            defaultValues: billingDetails ? { billingDetails } : undefined,
          }}
        />
      </div>

      {/* Error Display */}
      {error && (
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
      )}

      {/* Submit Button */}
      <Button
        type="submit"
        size="lg"
        fullWidth
        loading={isLoading || isProcessing}
        disabled={!stripe || !elements || isLoading || isProcessing}
      >
        {isLoading || isProcessing
          ? t("processing")
          : t("pay", { amount: formatGbpPrice(totalAmount) ?? "" })}
      </Button>

      {/* Security Notice */}
      <div
        className="text-xs text-center"
        style={{ color: "var(--foreground)", opacity: 0.7 }}
      >
        {t("secure")}
      </div>
    </form>
  );
}
