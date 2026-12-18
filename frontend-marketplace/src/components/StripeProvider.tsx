"use client";

import React from "react";
import { useLocale } from "next-intl";
import { Elements } from "@stripe/react-stripe-js";
import type { StripeElementLocale } from "@stripe/stripe-js";
import { stripePromise, getStripeOptions } from "@/config/stripe";
import type { Locale } from "@/i18n/locales";

/**
 * Language of Stripe's own card form and its error messages. Stripe has no Ukrainian,
 * so the Ukrainian site gets English rather than Russian.
 */
const STRIPE_LOCALES: Record<Locale, StripeElementLocale> = {
  en: "en-GB",
  ru: "ru",
  uk: "en-GB",
};

interface StripeProviderProps {
  children: React.ReactNode;
  clientSecret?: string;
}

export default function StripeProvider({
  children,
  clientSecret,
}: StripeProviderProps) {
  const locale = useLocale() as Locale;
  const options = {
    ...getStripeOptions(),
    locale: STRIPE_LOCALES[locale] ?? "en-GB",
    clientSecret,
  } as const;

  return (
    <Elements stripe={stripePromise} options={options}>
      {children}
    </Elements>
  );
}
