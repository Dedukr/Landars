"use client";

import { useCallback } from "react";
import { useTranslations } from "next-intl";
import { apiErrorMessage } from "@/utils/apiErrorMessage";

/** `(error, fallback?) => text` for toasts and inline errors; see `apiErrorMessage`. */
export function useApiErrorMessage(): (error: unknown, fallback?: string) => string {
  const t = useTranslations("apiErrors");
  return useCallback((error, fallback) => apiErrorMessage(error, t, fallback), [t]);
}
