"""Django admin: the translations of a catalogue row, folded away under the English.

The admin itself stays English. Each translatable admin gets a collapsed
"Translations" block with the Russian and Ukrainian text side by side and a status
table. Whatever a person types there is locked against automatic translation (until
emptied, or released with the "Reset manual edits" action).
"""

from __future__ import annotations

from django.conf import settings
from django.contrib import admin, messages
from django.db import transaction
from django.utils.html import format_html, format_html_join

from .content import translated_field_name
from .languages import LANGUAGE_NAMES, TARGET_LANGUAGES
from .models import TranslationRecord
from .registry import registered
from .services import (
    CURRENT,
    EMPTY,
    MANUAL,
    MANUAL_OUTDATED,
    MISSING,
    STALE,
    release_manual,
    translation_states,
)

STATUS_TEXT = {
    CURRENT: ("Up to date", "#1f7a3a"),
    MANUAL: ("Edited by hand", "#1d4ed8"),
    MANUAL_OUTDATED: ("Edited by hand - English changed since", "#b45309"),
    STALE: ("English changed - waiting for retranslation", "#b45309"),
    MISSING: ("Not translated yet", "#b91c1c"),
    EMPTY: ("-", "#6b7280"),
}

TRANSLATIONS_DESCRIPTION = (
    "Customers on the Russian and Ukrainian site see this text. It is translated "
    "automatically whenever the English changes. Anything you type here is kept as you "
    "wrote it and never overwritten automatically; empty a field to hand it back to "
    "automatic translation."
)


class TranslationAdminMixin:
    """Mix into a ``ModelAdmin`` of a model listed in ``localization.registry``."""

    def _translation_entry(self):
        return registered(self.model)

    def _translation_field_names(self) -> list[str]:
        entry = self._translation_entry()
        if entry is None:
            return []
        return [
            translated_field_name(f.name, lang) for f in entry.fields for lang in TARGET_LANGUAGES
        ]

    # ── Layout ───────────────────────────────────────────────────────────────

    def get_fieldsets(self, request, obj=None):
        fieldsets = super().get_fieldsets(request, obj)
        entry = self._translation_entry()
        if entry is None:
            return fieldsets
        hidden = set(self._translation_field_names()) | {"translation_status"}

        def strip(fields):
            kept = []
            for item in fields:
                if isinstance(item, (list, tuple)):
                    row = [f for f in item if f not in hidden]
                    if row:
                        kept.append(tuple(row))
                elif item not in hidden:
                    kept.append(item)
            return kept

        cleaned = [
            (name, {**options, "fields": strip(options.get("fields", ()))})
            for name, options in fieldsets
        ]
        rows = [
            tuple(translated_field_name(f.name, lang) for lang in TARGET_LANGUAGES)
            for f in entry.fields
        ]
        if obj is not None and obj.pk is not None:
            rows.insert(0, "translation_status")
        cleaned.append(
            (
                "Translations",
                {
                    "classes": ("collapse",),
                    "description": TRANSLATIONS_DESCRIPTION,
                    "fields": rows,
                },
            )
        )
        return cleaned

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        if "translation_status" not in readonly:
            readonly.append("translation_status")
        return readonly

    @admin.display(description="Status")
    def translation_status(self, obj):
        states = translation_states(obj) if obj is not None else {}
        if not states:
            return "-"
        entry = self._translation_entry()
        header = format_html_join(
            "",
            '<th style="text-align:left;padding:2px 12px 2px 0">{}</th>',
            ((LANGUAGE_NAMES[lang],) for lang in TARGET_LANGUAGES),
        )
        body = format_html_join(
            "",
            "<tr><td style='padding:2px 12px 2px 0'>{}</td>{}</tr>",
            (
                (
                    obj._meta.get_field(f.name).verbose_name.capitalize(),
                    format_html_join(
                        "",
                        '<td style="padding:2px 12px 2px 0;color:{}">{}</td>',
                        (
                            (STATUS_TEXT[states[f.name][lang]][1], STATUS_TEXT[states[f.name][lang]][0])
                            for lang in TARGET_LANGUAGES
                        ),
                    ),
                )
                for f in entry.fields
            ),
        )
        enabled = getattr(settings, "TRANSLATION_ENABLED", False)
        note = "" if enabled else format_html(
            '<p style="color:#b45309;margin:6px 0 0">Automatic translation is off on this '
            "server (no Anthropic API key): untranslated text shows in English.</p>"
        )
        return format_html(
            '<table style="border:0"><tr><th></th>{}</tr>{}</table>{}', header, body, note
        )

    # ── Saving: a typed translation is a person's work ──────────────────────

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        formfield = super().formfield_for_dbfield(db_field, request, **kwargs)
        if formfield is not None and db_field.name in self._translation_field_names():
            # Compare with the text the page was opened with, not with today's database: a
            # translation that arrived meanwhile would make an untouched field look edited.
            formfield.show_hidden_initial = True
        return formfield

    def save_model(self, request, obj, form, change):
        from .services import record_manual_edit

        entry = self._translation_entry()
        if entry is None:
            super().save_model(request, obj, form, change)
            return
        changed = set(form.changed_data)
        typed, untouched = [], []
        for f in entry.fields:
            for lang in TARGET_LANGUAGES:
                name = translated_field_name(f.name, lang)
                if name in changed:
                    typed.append((f.name, lang))
                else:
                    untouched.append(name)
        with transaction.atomic():
            if change and untouched:
                # The form still holds the text from when the page was opened: keep what
                # the database has now.
                current = (
                    self.model._default_manager.select_for_update()
                    .filter(pk=obj.pk)
                    .values(*untouched)
                    .first()
                )
                for name, value in (current or {}).items():
                    setattr(obj, name, value)
            obj._translations_being_typed = frozenset(typed)
            try:
                super().save_model(request, obj, form, change)
            finally:
                del obj._translations_being_typed
            for field_name, lang in typed:
                record_manual_edit(obj, field_name, lang)

    # ── Actions ──────────────────────────────────────────────────────────────

    def get_actions(self, request):
        actions = super().get_actions(request)
        if not self.has_change_permission(request):
            return actions  # they replace text and cost money: not for view-only staff
        for name in ("retranslate_selected", "reset_manual_translations"):
            func = getattr(type(self), name)
            actions[name] = (func, name, func.short_description)
        return actions

    def _queue(self, request, queryset, *, include_manual: bool) -> None:
        if not getattr(settings, "TRANSLATION_ENABLED", False):
            self.message_user(
                request,
                "Automatic translation is off on this server (no Anthropic API key).",
                level=messages.ERROR,
            )
            return
        from .tasks import translate_selected_task

        entry = self._translation_entry()
        pks = list(queryset.values_list("pk", flat=True))
        if pks:
            transaction.on_commit(
                lambda: translate_selected_task.delay(
                    entry.label, pks, include_manual=include_manual
                )
            )
        self.message_user(
            request,
            f"Queued {len(pks)} row(s) for translation. It takes a few minutes; "
            "reload the page to see the result.",
            level=messages.SUCCESS,
        )

    def retranslate_selected(self, request, queryset):
        self._queue(request, queryset, include_manual=False)

    retranslate_selected.short_description = (
        "Retranslate selected (keeps translations edited by hand)"
    )

    def reset_manual_translations(self, request, queryset):
        released = sum(release_manual(obj) for obj in queryset)
        if released:
            self.message_user(request, f"Released {released} hand-edited translation(s).")
        self._queue(request, queryset, include_manual=True)

    reset_manual_translations.short_description = (
        "Reset hand-edited translations and retranslate selected"
    )


@admin.register(TranslationRecord)
class TranslationRecordAdmin(admin.ModelAdmin):
    """Read-only bookkeeping: which English each translation was made from, and by whom."""

    list_display = ["content_type", "object_id", "field", "language", "is_manual", "translated_by", "updated_at"]
    list_filter = ["content_type", "language", "is_manual", "translated_by"]
    search_fields = ["field", "object_id"]
    readonly_fields = [f.name for f in TranslationRecord._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
