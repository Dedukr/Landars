"""Translate the gettext catalogues (server messages and customer emails) with Claude.

The English strings are extracted the standard way::

    python manage.py makemessages -l ru -l uk --no-obsolete --ignore=admin.py \
        --ignore='templates/admin/*' --ignore='static/*' --ignore='media/*' --ignore='db/*'

(``xgettext`` is needed for that step only; see ``translate_po``'s help). This module
then fills every entry that is empty or *fuzzy* (``msgmerge`` marks an entry fuzzy when
its English changed) and compiles the ``.mo`` files with polib, so ``msgfmt`` is never
needed. An entry someone corrected by hand is complete and not fuzzy, so it is never
touched again (unless ``force``).

Plural entries (``ngettext``) are sent as ICU plurals and come back with the four
Russian / Ukrainian categories, which map onto Django's ``Plural-Forms`` for ru and uk:
one -> msgstr[0], few -> [1], many -> [2], other -> [3].
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings

from .languages import LANGUAGE_NAMES, TARGET_LANGUAGES
from .translator import TranslationRequest, Translator
from .validation import PY_PLACEHOLDER, _blocks_after, top_level_branches

PLURAL_INDEX = {"one": 0, "few": 1, "many": 2, "other": 3}


@dataclass
class PoReport:
    translated: int = 0
    failed: list[str] = field(default_factory=list)
    planned: list[str] = field(default_factory=list)


def catalog_path(language: str) -> Path:
    return Path(settings.LOCALE_PATHS[0]) / language / "LC_MESSAGES" / "django.po"


def _key(entry) -> tuple[str, str, str]:
    return (entry.msgctxt or "", entry.msgid, entry.msgid_plural or "")


def needs_translation(entry) -> bool:
    return not entry.obsolete and bool(entry.msgid) and (entry.fuzzy or not entry.translated())


def _kind(entry) -> str:
    files = [path for path, _line in entry.occurrences]
    return "email" if files and all(p.startswith("templates/emails/") for p in files) else "server_message"


def _context(entry) -> str:
    files = sorted({path for path, _line in entry.occurrences})
    emails = [Path(p).stem.replace("_", " ") for p in files if p.startswith("templates/emails/")]
    parts = []
    if entry.msgctxt:
        parts.append(f"Meaning: {entry.msgctxt}.")
    if emails:
        parts.append(f"Part of the customer email(s): {', '.join(sorted(set(emails)))}.")
    code = [p for p in files if not p.startswith("templates/")]
    if code:
        parts.append(f"Shown by the website's server code in {', '.join(code)}.")
    if entry.comment:
        parts.append(entry.comment)
    if "python-format" in entry.flags:
        parts.append("Every %(name)s / %(name)d placeholder is filled in by the program.")
    return " ".join(parts)


def _source_text(entry) -> str:
    if entry.msgid_plural:
        return f"{{count, plural, one {{{entry.msgid}}} other {{{entry.msgid_plural}}}}}"
    return entry.msgid


def parse_plural_forms(icu: str) -> dict[int, str] | None:
    """``{0: one, 1: few, 2: many, 3: other}`` from an ICU plural, or None if malformed."""
    match = re.match(r"\s*\{\s*count\s*,\s*plural\s*,", icu)
    if not match or icu.rstrip()[-1:] != "}":
        return None
    branches = top_level_branches(_blocks_after(icu, icu.index("{")))
    if not set(PLURAL_INDEX) <= set(branches):
        return None
    return {index: branches[category] for category, index in PLURAL_INDEX.items()}


def _write_entry(entry, language: str, value: str) -> bool:
    if entry.msgid_plural:
        forms = parse_plural_forms(value)
        if forms is None:
            return False
        # Every form is used for some numbers (Russian "one" also covers 21, 31...): each
        # must print the number through the program's placeholder, never ICU's "#".
        required = {m.group(0) for m in PY_PLACEHOLDER.finditer(entry.msgid_plural)}
        for form in forms.values():
            if "#" in form or {m.group(0) for m in PY_PLACEHOLDER.finditer(form)} != required:
                return False
        entry.msgstr_plural = forms
    else:
        entry.msgstr = value
    if "fuzzy" in entry.flags:
        entry.flags.remove("fuzzy")
    entry.previous_msgid = None
    entry.previous_msgid_plural = None
    entry.previous_msgctxt = None
    return True


def _load(language: str):
    import polib

    path = catalog_path(language)
    if not path.exists():
        raise FileNotFoundError(
            f"{path} does not exist: run makemessages for {language} first (see translate_po --help)."
        )
    po = polib.pofile(str(path), wrapwidth=79)
    po.metadata["Language"] = language
    po.metadata["Content-Type"] = "text/plain; charset=UTF-8"
    po.metadata_is_fuzzy = False
    return po


def translate_catalogs(
    *,
    languages: tuple[str, ...] = TARGET_LANGUAGES,
    force: bool = False,
    dry_run: bool = False,
    translator: Translator | None = None,
) -> PoReport:
    """Fill the missing / fuzzy entries of every catalogue, then compile them."""
    report = PoReport()
    catalogs = {lang: _load(lang) for lang in languages}

    # One request per English string, asking only for the languages that need it.
    wanted: dict[tuple[str, str, str], dict] = {}
    for lang, po in catalogs.items():
        for entry in po:
            if entry.obsolete or not entry.msgid:
                continue
            if not (force or needs_translation(entry)):
                continue
            slot = wanted.setdefault(_key(entry), {"entry": entry, "languages": []})
            slot["languages"].append(lang)

    requests = []
    ids: dict[str, tuple[str, str, str]] = {}
    for n, (key, slot) in enumerate(sorted(wanted.items(), key=lambda kv: kv[0][1].lower())):
        entry = slot["entry"]
        rid = f"msg{n}"
        ids[rid] = key
        requests.append(
            TranslationRequest(
                id=rid,
                text=_source_text(entry),
                kind=_kind(entry),
                context=_context(entry),
                max_length=None,
                languages=tuple(slot["languages"]),
            )
        )
        report.planned += [f"{lang}: {entry.msgid[:70]}" for lang in slot["languages"]]

    if dry_run or not requests:
        if not dry_run:
            compile_catalogs(catalogs)
        return report

    translator = translator or Translator()
    results = translator.translate(requests)
    by_key = {lang: {_key(e): e for e in po} for lang, po in catalogs.items()}
    for req in requests:
        result = results.get(req.id)
        for lang in req.languages:
            entry = by_key[lang][ids[req.id]]
            value = result.values.get(lang) if result else None
            if value is None or not _write_entry(entry, lang, value):
                report.failed.append(f"{LANGUAGE_NAMES[lang]}: {entry.msgid[:70]}")
                continue
            report.translated += 1

    for lang, po in catalogs.items():
        po.save(str(catalog_path(lang)))
    compile_catalogs(catalogs)
    return report


def compile_catalogs(catalogs: dict | None = None) -> list[Path]:
    """Write ``django.mo`` next to each ``django.po`` (fuzzy and empty entries are skipped)."""
    catalogs = catalogs or {lang: _load(lang) for lang in TARGET_LANGUAGES if catalog_path(lang).exists()}
    written = []
    for lang, po in catalogs.items():
        target = catalog_path(lang).with_suffix(".mo")
        po.save_as_mofile(str(target))
        written.append(target)
    return written
