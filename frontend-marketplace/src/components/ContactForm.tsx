"use client";
import React, { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { Send, CheckCircle, AlertCircle } from "lucide-react";
import { httpClient, type HttpError } from "@/utils/httpClient";
import { API_ENDPOINTS } from "@/config/api";
import { useAuth } from "@/contexts/AuthContext";
import { useApiErrorMessage } from "@/hooks/useApiErrorMessage";
import { isLatinScriptText } from "@/utils/latinValidation";
import { normalizeEmail, validateEmail } from "@/utils/emailValidation";

const TOPICS = ["order", "product", "delivery", "return", "other"] as const;
/** Same limits as the API (backend/contact/serializers.py). */
const NAME_MAX = 100;
const MESSAGE_MIN = 10;
const MESSAGE_MAX = 5000;

type Field = "name" | "email" | "subject" | "message";
type FieldErrors = Partial<Record<Field, string>>;

const EMPTY_FORM = { name: "", email: "", subject: "", message: "" };

/** The API calls the topic `topic`; the form field is `subject`. */
const API_FIELD_TO_FORM: Record<string, Field> = {
  name: "name",
  email: "email",
  topic: "subject",
  message: "message",
};

/**
 * The Contact page form. Messages go to POST /api/contact/, which stores them and mails
 * them to the support inbox (reply-to: the customer). Names and emails must be in Latin
 * letters, as everywhere on the site; the message itself may be in any language.
 */
export default function ContactForm() {
  const t = useTranslations("contact.form");
  const tValidation = useTranslations("validation");
  const tEmail = useTranslations("emailValidation");
  const errorMessage = useApiErrorMessage();
  const { user } = useAuth();

  const [formState, setFormState] = useState(EMPTY_FORM);
  // Hidden from people: bots that fill every field give themselves away.
  const [website, setWebsite] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const prefilled = useRef(false);

  // Signed-in customers do not have to type their name and email again.
  useEffect(() => {
    if (!user || prefilled.current) return;
    prefilled.current = true;
    const fullName = [user.first_name, user.surname].filter(Boolean).join(" ");
    setFormState((prev) => ({
      ...prev,
      name: prev.name || fullName,
      email: prev.email || user.email || "",
    }));
  }, [user]);

  function handleChange(
    e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>
  ) {
    const name = e.target.name as Field;
    setFormState((prev) => ({ ...prev, [name]: e.target.value }));
    if (fieldErrors[name]) setFieldErrors((prev) => ({ ...prev, [name]: undefined }));
    if (formError) setFormError("");
  }

  function validate(): FieldErrors {
    const errors: FieldErrors = {};
    const name = formState.name.trim();
    if (!name) errors.name = t("errors.nameRequired");
    else if (!isLatinScriptText(name)) errors.name = tValidation("latinOnly");

    const email = normalizeEmail(formState.email);
    const emailResult = validateEmail(email, tEmail, { allowDisposable: true, checkTypos: false });
    if (!emailResult.isValid) errors.email = emailResult.error || tEmail("invalid");
    else if (!isLatinScriptText(email)) errors.email = tValidation("latinOnly");

    if (!formState.subject) errors.subject = t("errors.topicRequired");

    const message = formState.message.trim();
    if (!message) errors.message = t("errors.messageRequired");
    else if (message.length < MESSAGE_MIN) {
      errors.message = t("errors.messageTooShort", { min: MESSAGE_MIN });
    }
    return errors;
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (submitting) return;
    const errors = validate();
    setFieldErrors(errors);
    setFormError("");
    const firstInvalid = (Object.keys(errors) as Field[])[0];
    if (firstInvalid) {
      document.getElementById(firstInvalid)?.focus();
      return;
    }

    setSubmitting(true);
    try {
      await httpClient.post(`/api${API_ENDPOINTS.CONTACT}`, {
        name: formState.name.trim(),
        email: normalizeEmail(formState.email),
        topic: formState.subject,
        message: formState.message.trim(),
        website,
      });
      setSubmitted(true);
    } catch (err: unknown) {
      // The server answers {"error", "fields": {name: message}} in the site language.
      const data = (err as HttpError)?.response?.data as
        | { fields?: Record<string, string> }
        | undefined;
      const serverFields: FieldErrors = {};
      for (const [apiField, message] of Object.entries(data?.fields ?? {})) {
        const field = API_FIELD_TO_FORM[apiField];
        if (field && message) serverFields[field] = message;
      }
      if (Object.keys(serverFields).length) {
        setFieldErrors(serverFields);
      } else {
        setFormError(errorMessage(err, t("errors.sendFailed")));
      }
    } finally {
      setSubmitting(false);
    }
  }

  if (submitted) {
    return (
      <div className="text-center py-10" role="status">
        <div
          className="w-16 h-16 rounded-full flex items-center justify-center mx-auto mb-4"
          style={{ background: "var(--success-bg)" }}
        >
          <CheckCircle className="w-8 h-8" style={{ color: "var(--success-text)" }} aria-hidden />
        </div>
        <h3 className="text-xl font-bold mb-2" style={{ color: "var(--foreground)" }}>
          {t("sentTitle")}
        </h3>
        <p className="text-sm leading-relaxed" style={{ color: "var(--muted-foreground)" }}>
          {t("sentText")}
        </p>
        <button
          type="button"
          className="mt-6 text-sm font-medium transition-opacity hover:opacity-70"
          style={{ color: "var(--accent)" }}
          onClick={() => {
            setSubmitted(false);
            // Keep who wrote; clear what they wrote.
            setFormState((prev) => ({ ...EMPTY_FORM, name: prev.name, email: prev.email }));
          }}
        >
          {t("sendAnother")}
        </button>
      </div>
    );
  }

  const inputClass =
    "w-full px-3.5 py-2.5 rounded-lg text-sm border transition-colors outline-none";
  const inputStyle = (field: Field): React.CSSProperties => ({
    background: "var(--background)",
    color: "var(--foreground)",
    borderColor: fieldErrors[field] ? "var(--destructive)" : "var(--sidebar-border)",
  });
  const errorProps = (field: Field) =>
    fieldErrors[field]
      ? { "aria-invalid": true as const, "aria-describedby": `${field}-error` }
      : {};
  const renderError = (field: Field) =>
    fieldErrors[field] ? (
      <p id={`${field}-error`} className="mt-1.5 text-xs" style={{ color: "var(--destructive)" }}>
        {fieldErrors[field]}
      </p>
    ) : null;
  const labelFor = (field: Field, text: string) => (
    <label
      htmlFor={field}
      className="block text-sm font-medium mb-1.5"
      style={{ color: "var(--foreground)" }}
    >
      {text} <span style={{ color: "var(--destructive)" }}>*</span>
    </label>
  );

  return (
    <>
      <h2 className="text-xl font-semibold mb-6" style={{ color: "var(--foreground)" }}>
        {t("title")}
      </h2>
      <form onSubmit={handleSubmit} noValidate className="relative space-y-4">
        <div className="grid sm:grid-cols-2 gap-4">
          <div>
            {labelFor("name", t("name"))}
            <input
              type="text"
              id="name"
              name="name"
              required
              autoComplete="name"
              maxLength={NAME_MAX}
              value={formState.name}
              onChange={handleChange}
              placeholder={t("namePlaceholder")}
              className={inputClass}
              style={inputStyle("name")}
              {...errorProps("name")}
            />
            {renderError("name")}
          </div>
          <div>
            {labelFor("email", t("email"))}
            <input
              type="email"
              id="email"
              name="email"
              required
              autoComplete="email"
              inputMode="email"
              value={formState.email}
              onChange={handleChange}
              placeholder="your@email.com"
              className={inputClass}
              style={inputStyle("email")}
              {...errorProps("email")}
            />
            {renderError("email")}
          </div>
        </div>

        <div>
          {labelFor("subject", t("subject"))}
          <select
            id="subject"
            name="subject"
            required
            value={formState.subject}
            onChange={handleChange}
            className={inputClass}
            style={inputStyle("subject")}
            {...errorProps("subject")}
          >
            <option value="">{t("topics.placeholder")}</option>
            {TOPICS.map((topic) => (
              <option key={topic} value={topic}>
                {t(`topics.${topic}`)}
              </option>
            ))}
          </select>
          {renderError("subject")}
        </div>

        <div>
          {labelFor("message", t("message"))}
          <textarea
            id="message"
            name="message"
            rows={5}
            required
            maxLength={MESSAGE_MAX}
            value={formState.message}
            onChange={handleChange}
            placeholder={t("messagePlaceholder")}
            className={`${inputClass} resize-none`}
            style={inputStyle("message")}
            {...errorProps("message")}
          />
          {renderError("message")}
        </div>

        {/* Honeypot: off-screen, skipped by the keyboard and by screen readers. */}
        <div
          aria-hidden="true"
          style={{ position: "absolute", left: "-10000px", width: 1, height: 1, overflow: "hidden" }}
        >
          <label htmlFor="website">Website</label>
          <input
            type="text"
            id="website"
            name="website"
            tabIndex={-1}
            autoComplete="off"
            value={website}
            onChange={(e) => setWebsite(e.target.value)}
          />
        </div>

        {formError && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border px-3.5 py-3 text-sm"
            style={{ background: "#fef2f2", borderColor: "var(--destructive)", color: "var(--destructive)" }}
          >
            <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" aria-hidden />
            <span>{formError}</span>
          </div>
        )}

        <button
          type="submit"
          disabled={submitting}
          aria-busy={submitting}
          className="w-full inline-flex items-center justify-center gap-2 py-3 px-6 rounded-xl text-sm font-semibold transition-all duration-200 hover:opacity-90 disabled:opacity-60 disabled:cursor-not-allowed shadow-sm"
          style={{ background: "var(--btn-primary)", color: "white" }}
        >
          {submitting ? (
            <>
              <svg className="w-4 h-4 animate-spin" fill="none" viewBox="0 0 24 24" aria-hidden>
                <circle
                  className="opacity-25"
                  cx="12"
                  cy="12"
                  r="10"
                  stroke="currentColor"
                  strokeWidth="4"
                />
                <path
                  className="opacity-75"
                  fill="currentColor"
                  d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"
                />
              </svg>
              {t("sending")}
            </>
          ) : (
            <>
              <Send className="w-4 h-4" aria-hidden />
              {t("send")}
            </>
          )}
        </button>
      </form>
    </>
  );
}
