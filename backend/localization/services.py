"""Keep catalogue translations in step with the English source.

For every registered field and target language a translation is

* **missing** - no text yet,
* **stale** - the English changed since it was made (``TranslationRecord.source_hash``),
* **manual** - a person wrote it in the admin: never overwritten automatically,
* or **current**.

A stale machine translation is blanked as soon as the English changes
(:func:`blank_outdated`), with or without an API key: until the new text lands customers
read the current English, never an old ingredient or allergen list.

:func:`translate_instances` sends the missing and stale ones to Claude and writes the
answers back with ``QuerySet.update`` (no ``save()``: no slug rebuild, no signal loop),
then drops the storefront caches once. A translation is only written if the English it was
made from is still the current English and nobody marked the field manual meanwhile.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field

from celery.exceptions import SoftTimeLimitExceeded
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.db import transaction

from .content import translated_field_name
from .languages import TARGET_LANGUAGES
from .models import TranslationRecord, made_from, source_hash
from .registry import REGISTRY, TranslatableModel, registered
from .translator import TranslationRequest, Translator, _batches

logger = logging.getLogger("localization")

# An item is not sent again for a day, unless its English changes (the keys carry the
# source hash) or a run is forced, when it
#   * still fails after the translator's retries, or
#   * was in a batch that never finished (time limit, crash, refusal) this many times.
FAILURE_COOLDOWN_SECONDS = 24 * 60 * 60
MAX_UNFINISHED_ATTEMPTS = 2


def _cooldown_key(request_id: str, source: str) -> str:
    return f"localization:failed:{request_id}:{source_hash(source)}"


def _inflight_key(request_id: str, source: str) -> str:
    return f"localization:inflight:{request_id}:{source_hash(source)}"


# The cache only saves money: if it is unreachable, translate anyway rather than lose
# answers that were already paid for. Celery's time limit (an Exception subclass) still
# propagates, so the task stops where it should.
def _cache_get_many(keys: list[str]) -> dict:
    try:
        return cache.get_many(keys)
    except SoftTimeLimitExceeded:
        raise
    except Exception:  # noqa: BLE001
        logger.warning("translation: cache unavailable, cooldown not checked", exc_info=True)
        return {}


def _cache_set_many(values: dict, timeout: int) -> None:
    if not values:
        return
    try:
        cache.set_many(values, timeout)
    except SoftTimeLimitExceeded:
        raise
    except Exception:  # noqa: BLE001
        logger.warning("translation: cache unavailable, cooldown not recorded", exc_info=True)


def _cache_delete_many(keys: list[str]) -> None:
    if not keys:
        return
    try:
        cache.delete_many(keys)
    except SoftTimeLimitExceeded:
        raise
    except Exception:  # noqa: BLE001
        logger.warning("translation: cache unavailable", exc_info=True)


def _cost_nothing(exc: BaseException) -> bool:
    """
    The request was not answered and, as far as the API tells us, not billed: the
    connection failed or the API was overloaded/down after the SDK's own retries. Such a
    batch is retried next run instead of counting towards the cooldown. A timeout does
    count: the model may have been generating (and billing) when it hit.
    """
    try:
        import anthropic
    except ImportError:  # pragma: no cover - the package ships with the image
        return False
    if isinstance(exc, anthropic.APITimeoutError):
        return False
    if isinstance(exc, anthropic.APIConnectionError):
        return True
    if isinstance(exc, anthropic.APIStatusError):
        return exc.status_code == 429 or exc.status_code >= 500
    return False


def _cooling_down(request_id: str, source: str) -> bool:
    failed, inflight = _cooldown_key(request_id, source), _inflight_key(request_id, source)
    found = _cache_get_many([failed, inflight])
    return bool(found.get(failed)) or (found.get(inflight) or 0) >= MAX_UNFINISHED_ATTEMPTS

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
    deferred: int = 0  # items left for the next run: the time budget ran out
    cooling_down: int = 0  # items skipped: they failed recently with the same English

    def merge(self, other: "TranslationReport") -> None:
        self.translated += other.translated
        self.cleared += other.cleared
        self.failed += other.failed
        self.planned += other.planned
        self.deferred += other.deferred
        self.cooling_down += other.cooling_down


def _records_for(instances, entry: TranslatableModel) -> dict[tuple[int, str, str], TranslationRecord]:
    ct = ContentType.objects.get_for_model(entry.model)
    ids = [obj.pk for obj in instances]
    rows = TranslationRecord.objects.filter(content_type=ct, object_id__in=ids)
    return {(r.object_id, r.field, r.language): r for r in rows}


def field_state(obj, field_name: str, language: str, record: TranslationRecord | None) -> str:
    source = (getattr(obj, field_name, None) or "").strip()
    current = (getattr(obj, translated_field_name(field_name, language), None) or "").strip()
    if record is not None and record.is_manual:
        if source and not made_from(record.source_hash, source):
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
    if not made_from(record.source_hash, source):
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
    budget: "TimeBudget | None" = None,
) -> TranslationReport:
    """
    Translate what is missing or stale on ``instances`` (all of one model or mixed).

    Each batch is written as soon as it is answered, so a crash or time limit loses at
    most the batch in flight. With a ``budget``, no new batch starts once it is spent.
    """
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
                budget=budget,
            )
        )

    if report.translated or report.cleared:
        _invalidate_storefront_caches()
    return report


class TimeBudget:
    """A sweep's time allowance. The first batch always runs, so every sweep makes progress."""

    def __init__(self, seconds: float | None):
        self.deadline = None if seconds is None else time.monotonic() + seconds
        self.batches_started = 0

    def allows_another_batch(self) -> bool:
        if self.deadline is None or self.batches_started == 0:
            return True
        return time.monotonic() < self.deadline


def _translate_model_rows(entry, objs, *, force, include_manual, dry_run, translator, budget=None):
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
            if not force and not dry_run and _cooling_down(key, source):
                report.cooling_down += 1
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
    budget = budget or TimeBudget(None)
    batches = _batches(requests)
    try:
        for index, batch in enumerate(batches):
            if not budget.allows_another_batch():
                report.deferred += sum(len(b) for b in batches[index:])
                break
            budget.batches_started += 1
            _translate_batch(entry, batch, sources, translator, report)
    except BaseException:
        # A later batch raised (time limit, refusal): what earlier ones wrote is live.
        if report.translated:
            try:
                _invalidate_storefront_caches()
            except Exception:  # noqa: BLE001 - keep the original error for the caller
                logger.warning("translation: storefront caches not dropped", exc_info=True)
        raise
    return report


def _translate_batch(entry, batch, sources, translator, report) -> None:
    """One batch: mark it in flight, translate, write every answer, then record failures."""
    translator.client  # noqa: B018 - "translation is off" raises here, before anything counts
    inflight = {_inflight_key(req.id, sources[req.id]): req for req in batch}
    attempts = _cache_get_many(list(inflight))
    _cache_set_many(
        {key: (attempts.get(key) or 0) + 1 for key in inflight}, FAILURE_COOLDOWN_SECONDS
    )
    started = time.monotonic()
    try:
        results = translator.translate(batch)
    except Exception as exc:
        if _cost_nothing(exc):  # outage: put the counters back, retry next run
            _cache_set_many({k: v for k, v in attempts.items() if v}, FAILURE_COOLDOWN_SECONDS)
            _cache_delete_many([k for k in inflight if not attempts.get(k)])
        raise
    logger.info(
        "translation: batch of %d item(s) answered in %.0f s", len(batch), time.monotonic() - started
    )

    failed: dict[str, int] = {}
    for req in batch:
        result = results.get(req.id)
        _, pk, field_name = req.id.rsplit(":", 2)
        for lang in req.languages:
            value = result.values.get(lang) if result else None
            if value is None:
                report.failed.append(f"{req.id}_{lang}")
                failed[_cooldown_key(req.id, sources[req.id])] = 1
                continue
            if _write(entry, int(pk), field_name, lang, value, sources[req.id], translator.model):
                report.translated += 1
    _cache_set_many(failed, FAILURE_COOLDOWN_SECONDS)
    _cache_delete_many(list(inflight))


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


def blank_outdated(obj, *, keep: frozenset[tuple[str, str]] = frozenset()) -> int:
    """
    Empty the machine translations of ``obj`` made from English that has since changed, so
    customers see the current English until a new translation is written. Text a person
    wrote is kept. ``keep``: ``(field, language)`` pairs being typed in this very save.

    The record stays: its old source hash marks the text as outdated again if something
    writes it back from a stale copy of the row.
    """
    entry = registered(obj)
    if entry is None or obj.pk is None:
        return 0
    if not _outdated(obj, entry, _records_for([obj], entry), keep):
        return 0
    with transaction.atomic():
        row = entry.model.objects.select_for_update().filter(pk=obj.pk).first()
        if row is None:
            return 0
        names = [
            translated_field_name(field_name, lang)
            for field_name, lang in _outdated(row, entry, _records_for([row], entry), keep)
        ]
        if not names:
            return 0
        entry.model.objects.filter(pk=obj.pk).update(**{name: "" for name in names})
        transaction.on_commit(_invalidate_storefront_caches_safely)
    for name in names:
        setattr(obj, name, "")
    return len(names)


def _outdated(obj, entry, records, keep=frozenset()) -> list[tuple[str, str]]:
    return [
        (f.name, lang)
        for f in entry.fields
        for lang in TARGET_LANGUAGES
        if (f.name, lang) not in keep
        and field_state(obj, f.name, lang, records.get((obj.pk, f.name, lang))) == STALE
    ]


def blank_all_outdated() -> int:
    """``blank_outdated`` for every row: English changed by bulk updates sends no signal."""
    blanked = 0
    for entry in REGISTRY:
        for obj in objects_needing_work(entry):
            blanked += blank_outdated(obj)
    if blanked:
        logger.info("translation: %d outdated field(s) blanked, English shows meanwhile", blanked)
    return blanked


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
    """
    Hand every field of ``obj`` back to automatic translation. The text counts as outdated
    from now on, so even if no new translation comes, the sweep hides it. (Deleting the
    record would do the opposite: text without a record is taken for a person's work.)
    """
    ct = ContentType.objects.get_for_model(type(obj))
    return TranslationRecord.objects.filter(
        content_type=ct, object_id=obj.pk, is_manual=True
    ).update(is_manual=False, source_hash="")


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
          translator: Translator | None = None, limit: int | None = None,
          time_budget: float | None = None) -> TranslationReport:
    """
    Translate everything missing or stale across the registry.

    ``time_budget`` (seconds): stop starting batches once it is spent and leave the rest
    for the next run - what is done so far is already saved.
    """
    report = TranslationReport()
    wanted = {m.lower() for m in models} if models else None
    translator = translator if (translator or dry_run) else Translator()
    budget = TimeBudget(time_budget)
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
            translate_instances(
                objs, force=force, dry_run=dry_run, translator=translator, budget=budget
            )
        )
    if report.deferred:
        logger.info("translation: time budget spent, %d item(s) left for the next run", report.deferred)
    if report.cooling_down:
        logger.info("translation: %d item(s) skipped after failing recently", report.cooling_down)
    return report


def _invalidate_storefront_caches_safely() -> None:
    try:
        _invalidate_storefront_caches()
    except SoftTimeLimitExceeded:
        raise
    except Exception:  # noqa: BLE001 - the edit itself is saved; caches expire on their own
        logger.warning("translation: storefront caches not dropped", exc_info=True)


def _invalidate_storefront_caches() -> None:
    from api.services.holidays import invalidate_holiday_events_cache
    from api.signals import invalidate_category_list_caches, invalidate_product_list_caches

    invalidate_product_list_caches()
    invalidate_category_list_caches()
    invalidate_holiday_events_cache()
