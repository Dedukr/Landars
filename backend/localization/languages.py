"""The storefront's languages: one place for codes, names and how they appear in URLs.

The site is written in English (the source language, the only one staff edit and the one
the admin, Telegram, invoices and Slack always use). Russian and Ukrainian are translations
for customers. Codes are ISO 639-1 language codes; the Ukrainian storefront lives under
``/ua/`` because ``/uk/`` on a British shop reads as "United Kingdom" (``hreflang`` still
says ``uk``).
"""

from __future__ import annotations

SOURCE_LANGUAGE = "en"
TARGET_LANGUAGES: tuple[str, ...] = ("ru", "uk")
SITE_LANGUAGES: tuple[str, ...] = (SOURCE_LANGUAGE, *TARGET_LANGUAGES)

LANGUAGE_NAMES = {
    "en": "English",
    "ru": "Russian",
    "uk": "Ukrainian",
}

# Path segment of each language on the storefront (frontend routing uses the same map).
URL_PREFIXES = {
    "en": "en",
    "ru": "ru",
    "uk": "ua",
}

LANGUAGE_CHOICES = [(code, LANGUAGE_NAMES[code]) for code in SITE_LANGUAGES]


def normalize_language(value: str | None) -> str | None:
    """
    A supported site language for ``value`` (``"ru"``, ``"uk-UA"``, ``"ua"``, ``"EN"``),
    or ``None`` when it is not one of ours. ``"ua"`` is accepted because that is how the
    Ukrainian storefront spells itself in URLs.
    """
    if not value:
        return None
    code = str(value).strip().lower().replace("_", "-").split("-", 1)[0]
    if code == "ua":
        code = "uk"
    return code if code in SITE_LANGUAGES else None


def url_prefix(language: str | None) -> str:
    """``/ru`` style path prefix for ``language`` (English when unknown)."""
    return "/" + URL_PREFIXES.get(normalize_language(language) or SOURCE_LANGUAGE, "en")
