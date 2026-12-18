import type { HttpError } from "@/utils/httpClient";

/** `apiErrors` translator, or a test stand-in. */
export type ApiErrorTranslator = (key: string) => string;

/**
 * What to tell the customer about a failed request, in the site language.
 *
 * The server's own text (validation, "already reviewed", ...) is shown as is: the API
 * answers in the language the request was sent in. Everything this client makes up
 * itself (network, timeout, signed-out, bare "HTTP 500") is replaced by `apiErrors.*`;
 * so are errors thrown by our own code, whose English text is meant for logs.
 *
 * @param fallback text for a failure with nothing better to say; `apiErrors.unknown` if omitted
 */
export function apiErrorMessage(
  error: unknown,
  t: ApiErrorTranslator,
  fallback?: string
): string {
  const err = (error ?? {}) as HttpError;
  if (err.isSessionExpired) return t("sessionExpired");
  if (err.isTimeout) return t("timeout");
  if (err.isNetworkError) return t("network");
  if (err.response && err.hasServerMessage && err.message?.trim()) return err.message;
  if (err.response?.status === 429) return t("rateLimited");
  if (err.response && err.response.status >= 500) return t("server");
  return fallback ?? t("unknown");
}
