"""Read catalogue text in the language of the current request.

Translations live next to the English source on the same row (``name`` / ``name_ru`` /
``name_uk``). The English column stays the source of truth for staff, slugs, invoices and
notifications; customer-facing API code asks for :func:`tr` instead of the attribute.
A missing translation falls back to English, so a product added a minute ago is shown
in English until its translation lands, never as an empty title.
"""

from __future__ import annotations

from contextvars import ContextVar

from django.utils import translation
from django.utils.translation import pgettext_lazy

from .languages import SOURCE_LANGUAGE, normalize_language

# Storage badges and the storage suffix of order line names ("Pelmeni (Frozen)").
STORAGE_LABELS = {
    "frozen": pgettext_lazy("product storage badge", "Frozen"),
    "ready": pgettext_lazy("product storage badge", "Fresh"),
}
STORAGE_SUFFIXES = {
    "frozen": pgettext_lazy(
        "storage note appended to a product name on an order line, e.g. 'Pelmeni (Frozen)'",
        "Frozen",
    ),
    "ready": pgettext_lazy(
        "storage note appended to a product name on an order line, e.g. 'Cutlets (Fresh)'",
        "Fresh",
    ),
}


# The language a customer request named itself (set by ``SiteLanguageMiddleware``).
# Unlike ``current_language()`` it is None when nothing was asked for, so code that
# *remembers* a language (a user's preference, the language of an email) can tell "the
# customer reads English" from "no customer page is involved" (admin, Celery, shell).
_explicit_language: ContextVar[str | None] = ContextVar("site_language_explicit", default=None)


def current_language() -> str:
    """The language the current request asked for (English outside customer requests)."""
    return normalize_language(translation.get_language()) or SOURCE_LANGUAGE


def explicit_language() -> str | None:
    """The site language the current customer request explicitly named, else None."""
    return _explicit_language.get()


def translated_field_name(field: str, language: str) -> str:
    return f"{field}_{language}"


def tr(obj, field: str, language: str | None = None) -> str:
    """
    ``obj.<field>`` in ``language`` (default: the current request's), falling back to the
    English source when there is no translation. ``None`` reads as ``""``.
    """
    if obj is None:
        return ""
    source = getattr(obj, field, None) or ""
    language = normalize_language(language) if language else current_language()
    if not language or language == SOURCE_LANGUAGE:
        return source
    translated = getattr(obj, translated_field_name(field, language), None)
    return translated if translated and translated.strip() else source


def storage_label(storage: str | None, language: str | None = None) -> str:
    """The storefront badge for a storage value ("Frozen" / "Fresh"), localised."""
    label = STORAGE_LABELS.get(storage or "")
    if label is None:
        return storage or ""
    with translation.override(language or current_language()):
        return str(label)


def storage_suffix(storage: str | None, language: str | None = None) -> str:
    label = STORAGE_SUFFIXES.get(storage or "")
    if label is None:
        return ""
    with translation.override(language or current_language()):
        return str(label)
