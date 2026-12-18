"""Queue a translation whenever a translatable row is saved with new English text."""

from __future__ import annotations

import logging

from django.conf import settings
from django.db import transaction
from django.db.models.signals import post_save

from .registry import REGISTRY

logger = logging.getLogger("localization")


def _queue_translation(sender, instance, created=False, raw=False, update_fields=None, **kwargs):
    if raw or not getattr(settings, "TRANSLATION_ENABLED", False):
        return
    from .registry import registered
    from .services import needs_work

    entry = registered(sender)
    if entry is None:
        return
    if update_fields is not None:
        source_fields = {f.name for f in entry.fields}
        if not source_fields.intersection(update_fields):
            return  # counters and flags, no text changed
    if not needs_work(instance):
        return

    label, pk = entry.label, instance.pk

    def _enqueue():
        from .tasks import translate_object_task

        try:
            translate_object_task.delay(label, pk)
        except Exception:  # broker down: the periodic sweep picks it up later
            logger.exception("translation: could not queue %s#%s", label, pk)

    transaction.on_commit(_enqueue)


def connect() -> None:
    for entry in REGISTRY:
        post_save.connect(
            _queue_translation,
            sender=entry.model,
            dispatch_uid=f"localization.queue_translation.{entry.label}",
        )


connect()
