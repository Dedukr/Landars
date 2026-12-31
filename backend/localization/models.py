from __future__ import annotations

import hashlib

from django.contrib.contenttypes.models import ContentType
from django.db import models

from .languages import TARGET_LANGUAGES


def source_hash(text: str | None) -> str:
    """Stable fingerprint of an English source text (whitespace at the ends ignored)."""
    return hashlib.sha256((text or "").strip().encode("utf-8")).hexdigest()


def made_from(recorded_hash: str, text: str | None) -> bool:
    """
    Was a translation with ``recorded_hash`` made from this English? Line-break style does
    not count: a browser posts CRLF for text stored with LF, which is not an edit.
    """
    unix = (text or "").replace("\r\n", "\n")
    variants = (text, unix, unix.replace("\n", "\r\n"))
    return recorded_hash in {source_hash(variant) for variant in variants}


class TranslationRecord(models.Model):
    """
    Bookkeeping for one translated field in one language: which English text it was made
    from, and whether a person wrote it.

    * ``source_hash`` differs from the current English text -> the translation is stale.
    * ``is_manual`` -> a person edited it in the admin: automatic translation never
      overwrites it (the admin shows it as outdated when the English changes later).
    """

    LANGUAGE_CHOICES = [(code, code) for code in TARGET_LANGUAGES]

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    field = models.CharField(max_length=64)
    language = models.CharField(max_length=8, choices=LANGUAGE_CHOICES)
    source_hash = models.CharField(max_length=64)
    is_manual = models.BooleanField(
        default=False,
        help_text="Edited by a person: automatic translation leaves it alone.",
    )
    translated_by = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Model that wrote it, or 'admin' for a manual edit.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Translation record"
        verbose_name_plural = "Translation records"
        constraints = [
            models.UniqueConstraint(
                fields=["content_type", "object_id", "field", "language"],
                name="unique_translation_record",
            )
        ]
        indexes = [models.Index(fields=["content_type", "object_id"])]

    def __str__(self):
        return f"{self.content_type.model}#{self.object_id}.{self.field}_{self.language}"
