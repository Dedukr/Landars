"use client";

/**
 * ShopReviewForm
 * A self-contained, auth-aware component for submitting a general shop review.
 *
 * States handled:
 *  1. Loading  – fetching eligibility
 *  2. Anonymous – prompt to sign in
 *  3. Logged in, no orders – explain why they can't review
 *  4. Logged in, already reviewed – thank-you card with their review
 *  5. Eligible – full form with interactive stars, title, comment
 */

import React, { useState, useEffect, useCallback } from "react";
import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { toast } from "sonner";
import {
  CheckCircle2,
  ShoppingBag,
  LogIn,
  Send,
  Star,
  RefreshCw,
} from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { Textarea } from "@/components/ui/Textarea";
import AlertMessage from "@/components/AlertMessage";
import LoadingSpinner from "@/components/LoadingSpinner";
import { StarPicker, StarDisplay } from "./StarRating";
import ReviewPhotoPicker, {
  ReviewPhotoGallery,
  type ReviewPhotoDraft,
} from "./ReviewPhotoPicker";
import type { ReviewMeStatus } from "./types";
import { useAuth } from "@/contexts/AuthContext";
import { getAuthUrl } from "@/utils/authHelpers";
import { httpClient, type HttpError } from "@/utils/httpClient";
import { useApiErrorMessage } from "@/hooks/useApiErrorMessage";
import { useLocaleTag } from "@/i18n/useLocaleTag";
import { API_ENDPOINTS } from "@/config/api";
import { formatReviewDate } from "./ReviewCard";
import { uploadReviewImages } from "@/utils/uploadReviewImage";

// ── Types ─────────────────────────────────────────────────────────────────────

interface ShopReviewFormProps {
  /** Called after a successful submission so parent can refresh the review list */
  onSuccess?: () => void;
}

// ── Form state ────────────────────────────────────────────────────────────────

interface FormState {
  rating: number;
  title: string;
  comment: string;
}

/** String-keyed errors shown alongside form fields */
interface FormErrors {
  rating?: string;
  title?: string;
  comment?: string;
  images?: string;
}

const EMPTY_FORM: FormState = { rating: 0, title: "", comment: "" };
const COMMENT_MIN = 10;
const COMMENT_MAX = 2000;
const TITLE_MAX = 200;

/** First message per field from a DRF validation body (already in the site language). */
function serverFieldErrors(error: unknown): FormErrors | null {
  const data = (error as HttpError | undefined)?.response?.data;
  if (!data || typeof data !== "object") return null;
  const fields = data as Record<string, unknown>;
  const first = (key: keyof FormErrors) => {
    const value = fields[key];
    if (typeof value === "string") return value;
    return Array.isArray(value) && typeof value[0] === "string" ? value[0] : undefined;
  };
  const errs: FormErrors = {
    rating: first("rating"),
    title: first("title"),
    comment: first("comment"),
    images: first("images"),
  };
  return Object.values(errs).some(Boolean) ? errs : null;
}

// ── Main component ────────────────────────────────────────────────────────────

export default function ShopReviewForm({ onSuccess }: ShopReviewFormProps) {
  const t = useTranslations("reviews.shopForm");
  const errorMessage = useApiErrorMessage();
  const localeTag = useLocaleTag();
  const { user, loading: authLoading } = useAuth();

  const [status, setStatus] = useState<ReviewMeStatus | null>(null);
  const [statusLoading, setStatusLoading] = useState(false);
  const [statusError, setStatusError] = useState<string | null>(null);

  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [formErrors, setFormErrors] = useState<FormErrors>({});
  const [submitting, setSubmitting] = useState(false);
  const [photos, setPhotos] = useState<ReviewPhotoDraft[]>([]);

  // Fetch eligibility status whenever the user changes
  const fetchStatus = useCallback(async () => {
    if (!user) return;
    setStatusLoading(true);
    setStatusError(null);
    try {
      const data = await httpClient.get<ReviewMeStatus>(
        `/api${API_ENDPOINTS.REVIEWS.SHOP_ME}`
      );
      setStatus(data);
    } catch {
      setStatusError(t("statusFailed"));
    } finally {
      setStatusLoading(false);
    }
  }, [user, t]);

  useEffect(() => {
    fetchStatus();
  }, [fetchStatus]);

  // ── Validation ──────────────────────────────────────────────────────────────

  function validate(): boolean {
    const errs: FormErrors = {};
    if (!form.rating) errs.rating = t("errors.rating");
    if (!form.comment.trim()) errs.comment = t("errors.commentRequired");
    else if (form.comment.trim().length < COMMENT_MIN)
      errs.comment = t("errors.commentShort", { min: COMMENT_MIN });
    else if (form.comment.trim().length > COMMENT_MAX)
      errs.comment = t("errors.commentLong", { max: COMMENT_MAX });
    if (form.title && form.title.length > TITLE_MAX)
      errs.title = t("errors.titleLong", { max: TITLE_MAX });
    setFormErrors(errs);
    return Object.keys(errs).length === 0;
  }

  // ── Submit ──────────────────────────────────────────────────────────────────

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!validate()) return;
    setSubmitting(true);
    try {
      const files = photos.map((p) => p.file).filter((f): f is File => Boolean(f));
      const uploaded = files.length ? await uploadReviewImages(files) : [];
      const existingUrls = photos
        .filter((p) => !p.file && p.imageUrl)
        .map((p, i) => ({
          image_url: p.imageUrl as string,
          sort_order: uploaded.length + i,
        }));
      const images = [...uploaded, ...existingUrls];

      await httpClient.post(`/api${API_ENDPOINTS.REVIEWS.SHOP}`, {
        rating: form.rating,
        title: form.title.trim() || undefined,
        comment: form.comment.trim(),
        images: images.length ? images : undefined,
      });
      toast.success(t("submitted"));
      setForm(EMPTY_FORM);
      setFormErrors({});
      setPhotos([]);
      await fetchStatus();
      onSuccess?.();
    } catch (err: unknown) {
      const fieldErrors = serverFieldErrors(err);
      if (fieldErrors) {
        setFormErrors(fieldErrors);
        return;
      }
      toast.error(errorMessage(err));
    } finally {
      setSubmitting(false);
    }
  }

  // ── Loading states ──────────────────────────────────────────────────────────

  if (authLoading) {
    return <LoadingSpinner size="sm" text={t("loading")} className="min-h-[100px]" />;
  }

  // ── State 2: anonymous ──────────────────────────────────────────────────────

  if (!user) {
    return (
      <div
        className="rounded-2xl border p-8 sm:p-10 flex flex-col items-center text-center gap-5"
        style={{
          background: "var(--card-bg)",
          borderColor: "var(--sidebar-border)",
          boxShadow: "var(--card-shadow)",
        }}
      >
        <div
          className="w-16 h-16 rounded-2xl flex items-center justify-center"
          style={{ background: "rgba(217,164,65,0.1)" }}
        >
          <Star className="w-8 h-8" style={{ color: "var(--accent)" }} aria-hidden />
        </div>
        <div className="max-w-sm">
          <h3 className="text-xl font-bold mb-2" style={{ color: "var(--foreground)" }}>
            {t("shareTitle")}
          </h3>
          <p className="text-sm leading-relaxed" style={{ color: "var(--muted-foreground)" }}>
            {t("signInText")}
          </p>
        </div>
        <Link
          href={getAuthUrl({ mode: "signin", next: "/reviews" })}
          className="block w-full sm:w-auto"
        >
          <Button
            icon={<LogIn className="w-4 h-4" />}
            variant="primary"
            size="lg"
            fullWidth
            className="sm:w-auto"
          >
            {t("signInButton")}
          </Button>
        </Link>
      </div>
    );
  }

  // ── Eligibility loading ─────────────────────────────────────────────────────

  if (statusLoading) {
    return <LoadingSpinner size="sm" text={t("checking")} className="min-h-[120px]" />;
  }

  if (statusError) {
    return (
      <div className="space-y-3">
        <AlertMessage variant="error">{statusError}</AlertMessage>
        <Button
          variant="outline"
          size="sm"
          icon={<RefreshCw className="w-3.5 h-3.5" />}
          onClick={fetchStatus}
        >
          {t("tryAgain")}
        </Button>
      </div>
    );
  }

  // ── State 3: no orders ──────────────────────────────────────────────────────

  if (status && !status.has_order) {
    return (
      <div
        className="rounded-2xl border p-8 sm:p-10 flex flex-col items-center text-center gap-5"
        style={{
          background: "var(--card-bg)",
          borderColor: "var(--sidebar-border)",
          boxShadow: "var(--card-shadow)",
        }}
      >
        <div
          className="w-16 h-16 rounded-2xl flex items-center justify-center"
          style={{ background: "var(--sidebar-bg)" }}
        >
          <ShoppingBag className="w-8 h-8" style={{ color: "var(--muted-foreground)" }} aria-hidden />
        </div>
        <div className="max-w-sm">
          <h3 className="text-xl font-bold mb-2" style={{ color: "var(--foreground)" }}>
            {t("noOrderTitle")}
          </h3>
          <p className="text-sm leading-relaxed" style={{ color: "var(--muted-foreground)" }}>
            {t("noOrderText")}
          </p>
        </div>
        <Link href="/shop" className="block w-full sm:w-auto">
          <Button
            variant="primary"
            icon={<ShoppingBag className="w-4 h-4" />}
            size="lg"
            fullWidth
            className="sm:w-auto"
          >
            {t("noOrderButton")}
          </Button>
        </Link>
      </div>
    );
  }

  // ── State 4: already reviewed ───────────────────────────────────────────────

  if (status?.has_existing_review && status.review) {
    const r = status.review;
    return (
      <div
        className="rounded-2xl border overflow-hidden"
        style={{
          background: "var(--card-bg)",
          borderColor: "var(--sidebar-border)",
          boxShadow: "var(--card-shadow)",
        }}
      >
        {/* Success banner */}
        <div
          className="px-6 sm:px-8 py-5 flex items-start gap-4 border-b"
          style={{
            background: "var(--success-bg)",
            borderColor: "var(--success-border)",
          }}
        >
          <div
            className="w-10 h-10 rounded-xl flex items-center justify-center shrink-0 mt-0.5"
            style={{ background: "var(--success-border)" }}
          >
            <CheckCircle2 className="w-5 h-5" style={{ color: "var(--success-text)" }} aria-hidden />
          </div>
          <div>
            <p className="font-bold text-sm" style={{ color: "var(--success-text)" }}>
              {t("thanksTitle")}
            </p>
            <p className="text-sm mt-0.5" style={{ color: "var(--success-text)", opacity: 0.8 }}>
              {t("thanksText")}
            </p>
          </div>
        </div>

        {/* Their review preview */}
        <div className="px-6 sm:px-8 py-6 space-y-3">
          <div className="flex items-center gap-3">
            <StarDisplay value={r.rating} size="sm" />
            <span className="text-xs" style={{ color: "var(--muted-foreground)" }}>
              {t("submittedOn", { date: formatReviewDate(r.created_at, localeTag) })}
            </span>
          </div>
          {r.title && (
            <p className="font-semibold text-sm" style={{ color: "var(--foreground)" }}>
              {r.title}
            </p>
          )}
          <p className="text-sm leading-relaxed" style={{ color: "var(--foreground)" }}>
            {r.comment}
          </p>
          {r.images && r.images.length > 0 && (
            <ReviewPhotoGallery images={r.images} />
          )}
          <p className="text-xs pt-2" style={{ color: "var(--muted-foreground)" }}>
            {t("alreadySubmitted")}
          </p>
        </div>
      </div>
    );
  }

  // ── State 5: eligible — full form ───────────────────────────────────────────

  return (
    <form
      onSubmit={handleSubmit}
      noValidate
      className="rounded-2xl border overflow-hidden"
      style={{
        background: "var(--card-bg)",
        borderColor: "var(--sidebar-border)",
        boxShadow: "var(--card-shadow)",
      }}
    >
      {/* Form header */}
      <div
        className="px-6 sm:px-8 pt-6 sm:pt-8 pb-5 border-b"
        style={{ borderColor: "var(--sidebar-border)" }}
      >
        <h3 className="text-xl font-bold" style={{ color: "var(--foreground)" }}>
          {t("shareTitle")}
        </h3>
        <p className="text-sm mt-1.5 leading-relaxed" style={{ color: "var(--muted-foreground)" }}>
          {t("intro")}
        </p>
      </div>

      <div className="px-6 sm:px-8 py-6 sm:py-8 space-y-6">
        {/* Rating */}
        <div className="space-y-2">
          <label className="text-sm font-semibold" style={{ color: "var(--foreground)" }}>
            {t("rating")} <span style={{ color: "var(--destructive)" }}>*</span>
          </label>
          <StarPicker
            value={form.rating}
            onChange={(v) => {
              setForm((p) => ({ ...p, rating: v }));
              if (formErrors.rating) setFormErrors((p) => ({ ...p, rating: undefined }));
            }}
            size="xl"
          />
          {formErrors.rating && (
            <p className="text-xs" style={{ color: "var(--destructive)" }}>
              {formErrors.rating}
            </p>
          )}
        </div>

        {/* Optional title */}
        <Input
          label={t("titleLabel")}
          placeholder={t("titlePlaceholder")}
          value={form.title}
          onChange={(e) => {
            setForm((p) => ({ ...p, title: e.target.value }));
            if (formErrors.title) setFormErrors((p) => ({ ...p, title: undefined }));
          }}
          error={formErrors.title}
          fullWidth
          maxLength={TITLE_MAX}
        />

        {/* Comment */}
        <div className="space-y-1">
          <Textarea
            label={t("reviewLabel")}
            placeholder={t("reviewPlaceholder")}
            value={form.comment}
            onChange={(e) => {
              setForm((p) => ({ ...p, comment: e.target.value }));
              if (formErrors.comment) setFormErrors((p) => ({ ...p, comment: undefined }));
            }}
            error={formErrors.comment}
            fullWidth
            rows={5}
            maxLength={COMMENT_MAX}
          />
          <p className="text-xs text-right" style={{ color: "var(--muted-foreground)" }}>
            {form.comment.length} / {COMMENT_MAX}
          </p>
        </div>

        <ReviewPhotoPicker
          photos={photos}
          onChange={setPhotos}
          disabled={submitting}
          error={formErrors.images}
        />

        <Button
          type="submit"
          variant="primary"
          loading={submitting}
          icon={<Send className="w-4 h-4" />}
          fullWidth
          size="lg"
        >
          {submitting ? t("submitting") : t("post")}
        </Button>
      </div>
    </form>
  );
}
