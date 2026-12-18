"use client";

import React, { memo, useState, useEffect, useCallback, useMemo, useRef } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { useAuth } from "@/contexts/AuthContext";
import { getAuthUrl } from "@/utils/authHelpers";
import { httpClient } from "@/utils/httpClient";
import { useApiErrorMessage } from "@/hooks/useApiErrorMessage";
import { useLocaleTag } from "@/i18n/useLocaleTag";
import { formatReviewDate } from "@/components/reviews/ReviewCard";
import ReviewPhotoPicker, {
  ReviewPhotoGallery,
  type ReviewPhotoDraft,
} from "@/components/reviews/ReviewPhotoPicker";
import { uploadReviewImages } from "@/utils/uploadReviewImage";
import type { ReviewImage } from "@/components/reviews/types";
import { withLang } from "@/i18n/siteLanguage";

export interface Review {
  id: number;
  user: number;
  user_name: string;
  product: number | null;
  product_name: string | null;
  /** Which version was reviewed, e.g. "Lamb · Frozen" (empty for single products). */
  option_label?: string;
  review_type: "product" | "shop";
  rating: number;
  title: string;
  comment: string;
  is_approved: boolean;
  is_featured: boolean;
  created_at: string;
  is_verified_purchase?: boolean;
  images?: ReviewImage[];
}

interface ProductReviewBlockProps {
  /** The version being viewed; a new review is attached to it. */
  productId: number;
  /**
   * Identifies the list of reviews shown. Reviews belong to the whole card (every
   * filling / size / frozen / ready version), so the page passes the card's id and the
   * list is not reloaded when the visitor only moves to another version of it.
   * Defaults to ``productId``.
   */
  reviewsKey?: string | number;
}

const STAR_COLOR = "#f59e0b"; // amber-500
const STAR_EMPTY = "var(--muted-foreground)";

function StarRating({
  value,
  max = 5,
  size = "md",
  showValue,
}: {
  value: number;
  max?: number;
  size?: "sm" | "md" | "lg";
  showValue?: boolean;
}) {
  const t = useTranslations("reviews.stars");
  const format = useFormatter();
  const sizeMap = { sm: "text-sm", md: "text-base", lg: "text-2xl" };
  const sizeClass = sizeMap[size];
  const shown = format.number(Number(value), { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  return (
    <span className={`inline-flex items-center gap-1 ${sizeClass}`} aria-label={t("display", { value: shown })}>
      {Array.from({ length: max }, (_, i) => (
        <span key={i} style={{ color: i < Math.round(value) ? STAR_COLOR : STAR_EMPTY }}>
          ★
        </span>
      ))}
      {showValue !== false && size !== "sm" && (
        <span className="ml-1 font-medium tabular-nums" style={{ color: "var(--foreground)" }}>
          {shown}
        </span>
      )}
    </span>
  );
}

function getInitials(name: string): string {
  return name
    .trim()
    .split(/\s+/)
    .map((s) => s[0])
    .slice(0, 2)
    .join("")
    .toUpperCase() || "?";
}

function ProductReviewBlock({ productId, reviewsKey }: ProductReviewBlockProps) {
  const t = useTranslations("reviews.product");
  const tReviews = useTranslations("reviews");
  const errorMessage = useApiErrorMessage();
  const localeTag = useLocaleTag();
  const router = useRouter();
  const pathname = usePathname();
  const { user } = useAuth();
  const signInUrl = getAuthUrl({ mode: "signin", next: pathname });
  const [reviews, setReviews] = useState<Review[]>([]);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [formRating, setFormRating] = useState(5);
  const [formComment, setFormComment] = useState("");
  const [photos, setPhotos] = useState<ReviewPhotoDraft[]>([]);

  const productIdRef = useRef(productId);
  useEffect(() => {
    productIdRef.current = productId;
  }, [productId]);

  const listKey = reviewsKey ?? productId;

  const fetchReviews = useCallback(async () => {
    setError(null);
    try {
      const data = await fetch(withLang(`/api/products/${productIdRef.current}/reviews/`), {
        credentials: "include",
      }).then((r) => (r.ok ? r.json() : []));
      setReviews(Array.isArray(data) ? data : []);
    } catch {
      setReviews([]);
    } finally {
      setLoading(false);
    }
  }, []);

  // Only a different card needs its list (and the spinner); moving between versions
  // of one card keeps the reviews on screen untouched.
  useEffect(() => {
    setLoading(true);
    void fetchReviews();
  }, [listKey, fetchReviews]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!user) {
      router.push(signInUrl);
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const files = photos.map((p) => p.file).filter((f): f is File => Boolean(f));
      const uploaded = files.length ? await uploadReviewImages(files) : [];
      await httpClient.post(`/api/products/${productId}/reviews/`, {
        rating: formRating,
        comment: formComment.trim(),
        images: uploaded.length ? uploaded : undefined,
      });
      setFormRating(5);
      setFormComment("");
      setPhotos([]);
      await fetchReviews();
    } catch (err: unknown) {
      // A field error from the API (e.g. { rating: ["..."] }) is the most specific; it and
      // any other server text are already in the site language.
      const data = (err as { response?: { data?: unknown } } | null)?.response?.data;
      let message: string | null = null;
      if (data && typeof data === "object" && !("error" in data) && !("detail" in data)) {
        const firstVal = Object.values(data as Record<string, unknown>)[0];
        if (Array.isArray(firstVal) && typeof firstVal[0] === "string") message = firstVal[0];
      }
      message ??= errorMessage(err, t("submitFailed"));

      setError(message);
    } finally {
      setSubmitting(false);
    }
  };

  const { average, distribution, total } = useMemo(() => {
    const total = reviews.length;
    // distribution index mapping: 0→5★, 1→4★, 2→3★, 3→2★, 4→1★
    const counts = [0, 0, 0, 0, 0];
    if (total === 0) return { average: 0, distribution: counts, total: 0 };

    let sum = 0;
    reviews.forEach((r) => {
      // Clamp and normalise rating to 1–5 integer
      const rating = Math.min(5, Math.max(1, Math.round(r.rating)));
      sum += rating;
      const index = 5 - rating; // 5★→0, 4★→1, … 1★→4
      counts[index] += 1;
    });

    return {
      average: sum / total,
      distribution: counts,
      total,
    };
  }, [reviews]);

  return (
    <section
      className="rounded-xl border p-6 sm:p-8"
      style={{
        background: "var(--card-bg)",
        borderColor: "var(--sidebar-border)",
      }}
      aria-labelledby="reviews-heading"
    >
      <h2 id="reviews-heading" className="text-2xl font-semibold mb-6" style={{ color: "var(--foreground)" }}>
        {t("title")}
      </h2>

      {loading ? (
        <div className="py-8 text-center text-sm" style={{ color: "var(--muted-foreground)" }}>
          {t("loading")}
        </div>
      ) : (
        <>
          {/* Summary + distribution (standard pattern: average, count, bars) */}
          <div className="flex flex-col sm:flex-row gap-6 sm:gap-10 mb-8 pb-8" style={{ borderBottom: "1px solid var(--sidebar-border)" }}>
            <div className="flex flex-col items-start gap-1 min-w-[140px]">
              <StarRating value={average} size="lg" showValue={true} />
              <p className="text-sm" style={{ color: "var(--muted-foreground)" }}>
                {t("basedOn", { count: total })}
              </p>
            </div>
            <div className="flex-1 w-full max-w-xs">
              {[5, 4, 3, 2, 1].map((stars, i) => {
                const count = total ? distribution[i] ?? 0 : 0;
                const pct = total ? (count / total) * 100 : 0;
                return (
                  <div key={stars} className="flex items-center gap-3 py-1">
                    <span className="text-xs w-16 shrink-0 whitespace-nowrap" style={{ color: "var(--muted-foreground)" }}>
                      {tReviews("stars.option", { count: stars })}
                    </span>
                    <div className="flex-1 h-2 rounded-full overflow-hidden" style={{ background: "var(--sidebar-bg)" }}>
                      <div
                        className="h-full rounded-full transition-all"
                        style={{ width: `${pct}%`, background: STAR_COLOR }}
                      />
                    </div>
                    <span className="text-xs w-8 text-right tabular-nums" style={{ color: "var(--muted-foreground)" }}>
                      {count}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Write a review */}
          <div
            className="rounded-lg p-5 mb-8"
            style={{
              background: "var(--sidebar-bg)",
              border: "1px solid var(--sidebar-border)",
            }}
          >
            <h3 className="font-semibold mb-4" style={{ color: "var(--foreground)" }}>
              {t("write")}
            </h3>
            {user ? (
              <form onSubmit={handleSubmit} className="space-y-4">
                <div>
                  <label className="block text-sm font-medium mb-2" style={{ color: "var(--foreground)" }}>
                    {t("yourRating")}
                  </label>
                  <div className="flex gap-1">
                    {[1, 2, 3, 4, 5].map((r) => (
                      <button
                        key={r}
                        type="button"
                        onClick={() => setFormRating(r)}
                        className="p-1 rounded focus:outline-none focus:ring-2 focus:ring-offset-1"
                        style={{
                          color: r <= formRating ? STAR_COLOR : STAR_EMPTY,
                          fontSize: "1.5rem",
                          lineHeight: 1,
                        }}
                        aria-label={tReviews("stars.option", { count: r })}
                        aria-pressed={formRating === r}
                      >
                        ★
                      </button>
                    ))}
                  </div>
                </div>
                <div>
                  <label className="block text-sm font-medium mb-2" style={{ color: "var(--foreground)" }}>
                    {t("yourReview")}
                  </label>
                  <textarea
                    value={formComment}
                    onChange={(e) => setFormComment(e.target.value)}
                    rows={4}
                    className="w-full rounded-lg border px-3 py-2.5 text-sm resize-y"
                    style={{
                      background: "var(--card-bg)",
                      borderColor: "var(--sidebar-border)",
                      color: "var(--foreground)",
                    }}
                    placeholder={t("placeholder")}
                    maxLength={2000}
                  />
                  <p className="mt-1 text-xs" style={{ color: "var(--muted-foreground)" }}>
                    {formComment.length}/2000
                  </p>
                </div>
                <ReviewPhotoPicker
                  photos={photos}
                  onChange={setPhotos}
                  disabled={submitting}
                />
                {error && (
                  <p className="text-sm" style={{ color: "var(--destructive)" }}>
                    {error}
                  </p>
                )}
                <button
                  type="submit"
                  disabled={submitting}
                  className="px-5 py-2.5 rounded-lg font-medium text-sm disabled:opacity-50"
                  style={{
                    background: "var(--btn-primary)",
                    color: "var(--btn-primary-fg)",
                  }}
                >
                  {submitting ? t("submitting") : t("submit")}
                </button>
              </form>
            ) : (
              <div className="flex flex-col sm:flex-row sm:items-center gap-4">
                <p className="text-sm" style={{ color: "var(--muted-foreground)" }}>
                  {t("signInText")}
                </p>
                <Link
                  href={signInUrl}
                  className="inline-flex justify-center px-5 py-2.5 rounded-lg font-medium text-sm shrink-0"
                  style={{
                    background: "var(--btn-primary)",
                    color: "var(--btn-primary-fg)",
                  }}
                >
                  {t("signInButton")}
                </Link>
              </div>
            )}
          </div>

          {/* Review list */}
          <div>
            <h3 className="font-semibold mb-4" style={{ color: "var(--foreground)" }}>
              {total === 0 ? t("empty") : t("all")}
            </h3>
            {total === 0 ? (
              <p className="text-sm py-4" style={{ color: "var(--muted-foreground)" }}>
                {t("beFirst")}
              </p>
            ) : (
              <ul className="space-y-4">
                {reviews.map((review) => (
                  <li
                    key={review.id}
                    className="rounded-lg border p-4"
                    style={{
                      background: "var(--card-bg)",
                      borderColor: "var(--sidebar-border)",
                    }}
                  >
                    <div className="flex gap-3">
                      <div
                        className="w-10 h-10 rounded-full shrink-0 flex items-center justify-center text-sm font-medium"
                        style={{
                          background: "var(--sidebar-bg)",
                          color: "var(--foreground)",
                        }}
                        aria-hidden
                      >
                        {getInitials(review.user_name)}
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mb-1">
                          <span className="font-medium text-sm" style={{ color: "var(--foreground)" }}>
                            {review.user_name}
                          </span>
                          {review.option_label ? (
                            <span
                              className="inline-flex items-center px-2 py-0.5 rounded text-xs"
                              style={{
                                background: "var(--sidebar-bg)",
                                color: "var(--muted-foreground)",
                                border: "1px solid var(--sidebar-border)",
                              }}
                              title={t("versionReviewed")}
                            >
                              {review.option_label}
                            </span>
                          ) : null}
                          {review.is_verified_purchase && (
                            <span
                              className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium"
                              style={{
                                background: "var(--success)",
                                color: "white",
                              }}
                              title={t("verifiedPurchase")}
                            >
                              {t("purchased")}
                            </span>
                          )}
                          <span className="inline-flex items-center gap-0.5 text-sm">
                            {Array.from({ length: 5 }, (_, i) => (
                              <span key={i} style={{ color: i < review.rating ? STAR_COLOR : STAR_EMPTY }}>
                                ★
                              </span>
                            ))}
                          </span>
                          <span className="text-xs" style={{ color: "var(--muted-foreground)" }}>
                            {formatReviewDate(review.created_at, localeTag)}
                          </span>
                        </div>
                        {review.comment ? (
                          <p className="text-sm mt-2 leading-relaxed" style={{ color: "var(--foreground)" }}>
                            {review.comment}
                          </p>
                        ) : (
                          <p className="text-sm mt-2 italic" style={{ color: "var(--muted-foreground)" }}>
                            {tReviews("noComment")}
                          </p>
                        )}
                        {review.images && review.images.length > 0 && (
                          <div className="mt-3">
                            <ReviewPhotoGallery images={review.images} />
                          </div>
                        )}
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </>
      )}
    </section>
  );
}

export default memo(ProductReviewBlock);
