"""Keep catalogue translations in step with the English source.

For every registered field and target language a translation is

* **missing** - no text yet,
* **stale** - the English changed since it was made (``TranslationRecord.source_hash``),
* **manual** - a person wrote it in the admin: never overwritten automatically,
* or **current**.

:func:`translate_instances` sends the missing and stale ones to Claude and writes the
answers back with ``QuerySet.update`` (no ``save()``: no slug rebuild, no signal loop),
then drops the storefront caches once. A translation is only written if the English it was
made from is still the current English and nobody marked the field manual meanwhile.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field

from django.contrib.contenttypes.models import ContentType
from django.db import transaction

from .content import translated_field_name
from .languages import TARGET_LANGUAGES
from .models import TranslationRecord, source_hash
from .registry import REGISTRY, TranslatableModel, registered
from .translator import TranslationRequest, Translator

logger = logging.getLogger("localization")

MISSING, STALE, MANUAL, MANUAL_OUTDATED, CURRENT, EMPTY = (
    "missing",
    "stale",
    "manual",
    "manual_outdated",
    "current",
    "empty",
)


@dataclass
class TranslationReport:
    translated: int = 0
    cleared: int = 0
    failed: list[str] = field(default_factory=list)
    planned: list[str] = field(default_factory=list)

    def merge(self, other: "TranslationReport") -> None:
        self.translated += other.translated
        self.cleared += other.cleared
        self.failed += other.failed
        self.planned += other.planned


def _records_for(instances, entry: TranslatableModel) -> dict[tuple[int, str, str], TranslationRecord]:
    ct = ContentType.objects.get_for_model(entry.model)
    ids = [obj.pk for obj in instances]
    rows = TranslationRecord.objects.filter(content_type=ct, object_id__in=ids)
    return {(r.object_id, r.field, r.language): r for r in rows}


def field_state(obj, field_name: str, language: str, record: TranslationRecord | None) -> str:
    source = (getattr(obj, field_name, None) or "").strip()
    current = (getattr(obj, translated_field_name(field_name, language), None) or "").strip()
    if record is not None and record.is_manual:
        if source and record.source_hash != source_hash(source):
            return MANUAL_OUTDATED
        return MANUAL
    if not source:
        return STALE if current else EMPTY
    if record is None:
        # Text with no record was written outside this system (shell, import): treat it
        # as a person's work rather than overwrite it.
        return MANUAL if current else MISSING
    if not current:
        return MISSING
    if record.source_hash != source_hash(source):
        return STALE
    return CURRENT


def translation_states(obj) -> dict[str, dict[str, str]]:
    """``{field: {language: state}}`` for one instance (used by the admin)."""
    entry = registered(obj)
    if entry is None or obj.pk is None:
        return {}
    records = _records_for([obj], entry)
    return {
        f.name: {
            lang: field_state(obj, f.name, lang, records.get((obj.pk, f.name, lang)))
            for lang in TARGET_LANGUAGES
        }
        for f in entry.fields
    }


def needs_work(obj, *, force: bool = False, include_manual: bool = False) -> list[tuple[str, str]]:
    """``(field, language)`` pairs to (re)translate or clear for ``obj``."""
    entry = registered(obj)
    if entry is None:
        return []
    records = _records_for([obj], entry)
    return _needs_work(obj, entry, records, force=force, include_manual=include_manual)


def _needs_work(obj, entry, records, *, force: bool, include_manual: bool) -> list[tuple[str, str]]:
    work = []
    for f in entry.fields:
        for lang in TARGET_LANGUAGES:
            state = field_state(obj, f.name, lang, records.get((obj.pk, f.name, lang)))
            if state in (MISSING, STALE):
                work.append((f.name, lang))
            elif state == CURRENT and force:
                work.append((f.name, lang))
            elif state in (MANUAL, MANUAL_OUTDATED) and include_manual:
                source = (getattr(obj, f.name, None) or "").strip()
                if source:
                    work.append((f.name, lang))
    return work


def _request_context(obj, entry: TranslatableModel, field_name: str) -> str:
    context = entry.describe(obj)
    if field_name != "name" and getattr(obj, "name", None):
        context = f'Belongs to "{obj.name}". {context}'
    return context.strip()


def translate_instances(
    instances,
    *,
    force: bool = False,
    include_manual: bool = False,
    dry_run: bool = False,
    translator: Translator | None = None,
) -> TranslationReport:
    """Translate what is missing or stale on ``instances`` (all of one model or mixed)."""
    report = TranslationReport()
    by_entry: dict[str, list] = defaultdict(list)
    for obj in instances:
        entry = registered(obj)
        if entry is not None and obj.pk is not None:
            by_entry[entry.label].append(obj)

    for label, objs in by_entry.items():
        entry = registered(label)
        report.merge(
            _translate_model_rows(
                entry,
                objs,
                force=force,
                include_manual=include_manual,
                dry_run=dry_run,
                translator=translator,
            )
        )

    if report.translated or report.cleared:
        _invalidate_storefront_caches()
    return report


def _translate_model_rows(entry, objs, *, force, include_manual, dry_run, translator):
    report = TranslationReport()
    records = _records_for(objs, entry)
    requests: list[TranslationRequest] = []
    clear: list[tuple[object, str, str]] = []
    sources: dict[str, str] = {}

    for obj in objs:
        work = _needs_work(obj, entry, records, force=force, include_manual=include_manual)
        by_field: dict[str, list[str]] = defaultdict(list)
        for field_name, lang in work:
            by_field[field_name].append(lang)
        for field_name, langs in by_field.items():
            source = (getattr(obj, field_name, None) or "").strip()
            key = f"{entry.label}:{obj.pk}:{field_name}"
            if not source:
                for lang in langs:
                    clear.append((obj, field_name, lang))
                continue
            spec = entry.field(field_name)
            sources[key] = source
            requests.append(
                TranslationRequest(
                    id=key,
                    text=source,
                    kind=spec.kind,
                    context=_request_context(obj, entry, field_name),
                    max_length=spec.max_length,
                    languages=tuple(langs),
                )
            )
            report.planned += [f"{key}_{lang}" for lang in langs]

    if dry_run:
        report.planned += [f"{entry.label}:{o.pk}:{f}_{l} (clear)" for o, f, l in clear]
        return report

    for obj, field_name, lang in clear:
        _write(entry, obj.pk, field_name, lang, "", None, "")
        report.cleared += 1

    if not requests:
        return report

    translator = translator or Translator()
    results = translator.translate(requests)
    for req in requests:
        result = results.get(req.id)
        _, pk, field_name = req.id.rsplit(":", 2)
        for lang in req.languages:
            value = result.values.get(lang) if result else None
            if value is None:
                report.failed.append(f"{req.id}_{lang}")
                continue
            if _write(entry, int(pk), field_name, lang, value, sources[req.id], translator.model):
                report.translated += 1
    return report


def _write(entry, pk: int, field_name: str, lang: str, value: str, source: str | None, model: str) -> bool:
    """
    Store one translation if it is still wanted: the English it was made from is the
    current English and nobody marked the field manual while the request ran.
    """
    model_cls = entry.model
    ct = ContentType.objects.get_for_model(model_cls)
    with transaction.atomic():
        row = model_cls.objects.select_for_update().filter(pk=pk).first()
        if row is None:
            return False
        record = TranslationRecord.objects.filter(
            content_type=ct, object_id=pk, field=field_name, language=lang
        ).first()
        if record is not None and record.is_manual:
            return False
        current_source = (getattr(row, field_name, None) or "").strip()
        expected_source = source if source is not None else ""
        if current_source != expected_source:
            return False  # English changed meanwhile: the next run handles the new text
        model_cls.objects.filter(pk=pk).update(**{translated_field_name(field_name, lang): value})
        if source is None:
            TranslationRecord.objects.filter(
                content_type=ct, object_id=pk, field=field_name, language=lang
            ).delete()
        else:
            TranslationRecord.objects.update_or_create(
                content_type=ct,
                object_id=pk,
                field=field_name,
                language=lang,
                defaults={
                    "source_hash": source_hash(source),
                    "is_manual": False,
                    "translated_by": model,
                },
            )
    return True


def record_manual_edit(obj, field_name: str, lang: str) -> None:
    """A person typed this translation: remember it, and against which English."""
    ct = ContentType.objects.get_for_model(type(obj))
    value = (getattr(obj, translated_field_name(field_name, lang), None) or "").strip()
    if not value:
        # Emptied by hand: hand the field back to automatic translation.
        TranslationRecord.objects.filter(
            content_type=ct, object_id=obj.pk, field=field_name, language=lang
        ).delete()
        return
    TranslationRecord.objects.update_or_create(
        content_type=ct,
        object_id=obj.pk,
        field=field_name,
        language=lang,
        defaults={
            "source_hash": source_hash(getattr(obj, field_name, None) or ""),
            "is_manual": True,
            "translated_by": "admin",
        },
    )


def release_manual(obj) -> int:
    """Hand every field of ``obj`` back to automatic translation (records deleted)."""
    ct = ContentType.objects.get_for_model(type(obj))
    deleted, _ = TranslationRecord.objects.filter(
        content_type=ct, object_id=obj.pk, is_manual=True
    ).delete()
    return deleted


def objects_needing_work(entry: TranslatableModel, *, force: bool = False) -> list:
    """Every row of ``entry``'s model with something to translate or clear."""
    objs = list(entry.model.objects.all().order_by("pk"))
    out = []
    for start in range(0, len(objs), 200):
        chunk = objs[start : start + 200]
        records = _records_for(chunk, entry)
        out += [
            o
            for o in chunk
            if _needs_work(o, entry, records, force=force, include_manual=False)
        ]
    return out


def sweep(*, force: bool = False, dry_run: bool = False, models: list[str] | None = None,
          translator: Translator | None = None, limit: int | None = None) -> TranslationReport:
    """Translate everything missing or stale across the registry."""
    report = TranslationReport()
    wanted = {m.lower() for m in models} if models else None
    translator = translator if (translator or dry_run) else Translator()
    for entry in REGISTRY:
        if wanted and entry.label.lower() not in wanted and entry.label.split(".")[1].lower() not in wanted:
            continue
        objs = objects_needing_work(entry, force=force)
        if limit is not None:
            objs = objs[:limit]
        if not objs:
            continue
        logger.info("translation: %s rows of %s need work", len(objs), entry.label)
        report.merge(
            translate_instances(objs, force=force, dry_run=dry_run, translator=translator)
        )
    return report


def _invalidate_storefront_caches() -> None:
    from api.services.holidays import invalidate_holiday_events_cache
    from api.signals import invalidate_category_list_caches, invalidate_product_list_caches

    invalidate_product_list_caches()
    invalidate_category_list_caches()
    invalidate_holiday_events_cache()
