import { apiErrorMessage } from "../apiErrorMessage";
import type { HttpError } from "../httpClient";
import { enTranslator } from "@/test-utils/intl";

const t = enTranslator("apiErrors");

function httpError(fields: Partial<HttpError>, message = "x"): HttpError {
  return Object.assign(new Error(message), fields);
}

describe("apiErrorMessage", () => {
  it("shows the server's own text (already in the site language)", () => {
    const err = httpError(
      { response: { status: 400, data: { error: "Вы уже оставили отзыв." } }, hasServerMessage: true },
      "Вы уже оставили отзыв."
    );
    expect(apiErrorMessage(err, t)).toBe("Вы уже оставили отзыв.");
  });

  it("replaces client-made messages with the catalog's", () => {
    expect(apiErrorMessage(httpError({ isNetworkError: true }), t)).toBe(t("network"));
    expect(apiErrorMessage(httpError({ isTimeout: true }), t)).toBe(t("timeout"));
    expect(apiErrorMessage(httpError({ isSessionExpired: true }), t)).toBe(t("sessionExpired"));
  });

  it("never shows a bare HTTP status", () => {
    const err = httpError(
      { response: { status: 502, data: null }, hasServerMessage: false },
      "HTTP 502: Bad Gateway"
    );
    expect(apiErrorMessage(err, t)).toBe(t("server"));
    const limited = httpError({ response: { status: 429, data: null }, hasServerMessage: false });
    expect(apiErrorMessage(limited, t)).toBe(t("rateLimited"));
  });

  it("uses the fallback for our own errors and unknown values", () => {
    expect(apiErrorMessage(new Error("Upload succeeded but no public URL was returned."), t, "F")).toBe("F");
    expect(apiErrorMessage(undefined, t)).toBe(t("unknown"));
    expect(apiErrorMessage("boom", t)).toBe(t("unknown"));
  });
});
