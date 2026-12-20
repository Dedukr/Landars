"""Background translation: right after an edit, and a periodic catch-up sweep."""

from __future__ import annotations

import logging

from celery import shared_task
from django.conf import settings
from django.core.cache import cache

from .registry import registered
from .services import sweep, translate_instances
from .translator import TranslationUnavailable

logger = logging.getLogger("localization")

SWEEP_LOCK_KEY = "localization:sweep:lock"
SWEEP_LOCK_SECONDS = 30 * 60
SWEEP_SOFT_TIME_LIMIT = 10 * 60
SWEEP_ROOM_FOR_LAST_BATCH = 5 * 60


def sweep_budget() -> int:
    """The configured budget, capped so the batch in flight still fits the time limit."""
    configured = int(getattr(settings, "TRANSLATION_SWEEP_BUDGET_SECONDS", 180))
    return max(0, min(configured, SWEEP_SOFT_TIME_LIMIT - SWEEP_ROOM_FOR_LAST_BATCH))


@shared_task(
    bind=True,
    autoretry_for=(ConnectionError, TimeoutError),
    retry_backoff=60,
    retry_backoff_max=900,
    max_retries=5,
)
def translate_object_task(
    self, label: str, pk: int, force: bool = False, include_manual: bool = False
) -> dict:
    """
    Translate one row: queued on commit by ``signals.py`` after an edit, and by the
    admin's "Retranslate" actions (``force`` redoes current machine translations,
    ``include_manual`` also replaces text a person wrote).
    """
    if not getattr(settings, "TRANSLATION_ENABLED", False):
        return {"skipped": "translation disabled"}
    entry = registered(label)
    if entry is None:
        return {"skipped": f"{label} is not translatable"}
    obj = entry.model.objects.filter(pk=pk).first()
    if obj is None:
        return {"skipped": "row deleted"}
    try:
        report = translate_instances([obj], force=force, include_manual=include_manual)
    except TranslationUnavailable as exc:
        logger.warning("translation: %s#%s not translated: %s", label, pk, exc)
        return {"skipped": str(exc)}
    if report.failed:
        logger.warning("translation: %s#%s failed fields: %s", label, pk, report.failed)
    return {"translated": report.translated, "cleared": report.cleared, "failed": report.failed}


@shared_task(
    # The sweep stops starting batches after TRANSLATION_SWEEP_BUDGET_SECONDS; the
    # limits leave room for the batch already in flight (up to ~3 model calls).
    soft_time_limit=SWEEP_SOFT_TIME_LIMIT,
    time_limit=SWEEP_SOFT_TIME_LIMIT + 60,
)
def translate_stale_content_task() -> dict:
    """
    Catch-up: anything missing or stale (bulk edits, imports, an API outage when the
    edit happened). Cheap when everything is current - no request is made. Work is saved
    batch by batch; what does not fit the time budget is left for the next run.
    """
    if not getattr(settings, "TRANSLATION_ENABLED", False):
        return {"skipped": "translation disabled"}
    if not cache.add(SWEEP_LOCK_KEY, "1", SWEEP_LOCK_SECONDS):
        return {"skipped": "another sweep is running"}
    try:
        report = sweep(time_budget=sweep_budget())
    except TranslationUnavailable as exc:
        logger.warning("translation sweep stopped: %s", exc)
        return {"skipped": str(exc)}
    finally:
        cache.delete(SWEEP_LOCK_KEY)
    if report.failed:
        logger.warning("translation sweep: %d field(s) failed: %s", len(report.failed), report.failed[:20])
    return {
        "translated": report.translated,
        "cleared": report.cleared,
        "failed": len(report.failed),
        "deferred": report.deferred,
        "cooling_down": report.cooling_down,
    }
