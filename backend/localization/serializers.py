"""DRF helpers: show catalogue text in the request's language."""

from __future__ import annotations

from .content import current_language, tr


class LocalizedFieldsMixin:
    """
    Replace ``localized_fields`` in the serialized output with their translation for
    the current request's language (English source when there is none).

    Only the output changes: validation and saving keep working on the English fields,
    so staff writes through the same serializer are unaffected.

    ``source_copies`` additionally emits ``<field>_en`` with the English source, for
    client logic that must not depend on the display language (matching, icons).
    """

    localized_fields: tuple[str, ...] = ()
    source_copies: tuple[str, ...] = ()

    def to_representation(self, instance):
        data = super().to_representation(instance)
        language = current_language()
        if language != "en":
            for name in self.localized_fields:
                if name in data:
                    data[name] = tr(instance, name, language) or data[name]
        for name in self.source_copies:
            data[f"{name}_en"] = getattr(instance, name, None)
        return data
