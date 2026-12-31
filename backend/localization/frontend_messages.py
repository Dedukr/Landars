"""Translate the storefront's interface catalogue (``frontend-marketplace/messages``) with Claude.

``en.json`` is the source. ``ru.json`` and ``uk.json`` are written here and may be
corrected by hand afterwards. ``translation-state.json`` remembers, for every key and
language, which English text a translation was made from and what was written, which
gives the same states as translated database content (``services.py``):

* **missing** - no translation yet;
* **current** - made from the current English, untouched since;
* **stale** - the English changed since: translated again automatically;
* **manual** - corrected by hand (the text is not what was written here, or nothing here
  wrote it): never overwritten automatically. When the English changes later it becomes
  **manual_outdated**: reported, and translated again only with ``include_manual``.

A hand correction is noticed on the next run and adopted: from then on it counts as made
from the English current at that moment (whoever corrects a line reads today's English).

``translator-notes.json`` adds context to single keys or whole namespaces (``notes``) and
lists keys whose English is used as is (``keepEnglish``: brand names, sample inputs).

The same validator as everything else checks each answer (ICU placeholders and plurals,
rich-text tags, script mixing, line breaks); a string that keeps failing stays missing,
and the site shows the English one until the next run.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings

from .languages import LANGUAGE_NAMES, TARGET_LANGUAGES
from .translator import TranslationRequest, Translator

SOURCE_FILE = "en.json"
STATE_FILE = "translation-state.json"
NOTES_FILE = "translator-notes.json"

MISSING = "missing"
CURRENT = "current"
STALE = "stale"
MANUAL = "manual"
MANUAL_OUTDATED = "manual_outdated"

SHORT_TEXT = 40


def default_messages_dir() -> Path:
    configured = getattr(settings, "FRONTEND_MESSAGES_DIR", "")
    if configured:
        return Path(configured)
    return Path(settings.BASE_DIR).parent / "frontend-marketplace" / "messages"


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# --- catalogue files ------------------------------------------------------------------


def flatten(tree: dict, prefix: str = "") -> dict[str, str]:
    """``{"cart": {"title": "Basket"}}`` -> ``{"cart.title": "Basket"}``."""
    flat: dict[str, str] = {}
    for key, value in tree.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            flat.update(flatten(value, path))
        elif isinstance(value, str):
            flat[path] = value
        else:
            raise ValueError(f"{path}: messages must be strings, not {type(value).__name__}")
    return flat


def nest_like(source: dict, values: dict[str, str], prefix: str = "") -> dict:
    """The keys of ``values`` as a tree, in the order of ``source`` (a translated catalogue
    reads side by side with en.json). Namespaces without a value are left out."""
    tree: dict = {}
    for key, value in source.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            child = nest_like(value, values, path)
            if child:
                tree[key] = child
        elif path in values:
            tree[key] = values[path]
    return tree


def _read_json(path: Path, default):
    if not path.exists():
        return default
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def _write_json(path: Path, data) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


@dataclass
class Notes:
    notes: dict[str, str] = field(default_factory=dict)
    keep_english: set[str] = field(default_factory=set)

    @classmethod
    def load(cls, path: Path) -> Notes:
        raw = _read_json(path, {})
        return cls(
            notes={k: v for k, v in raw.get("notes", {}).items() if isinstance(v, str)},
            keep_english=set(raw.get("keepEnglish", [])),
        )

    def for_key(self, key: str) -> list[str]:
        """Notes of the key itself and of every namespace above it, outermost first."""
        parts = key.split(".")
        scopes = (".".join(parts[:i]) for i in range(1, len(parts) + 1))
        return [self.notes[scope] for scope in scopes if scope in self.notes]

    def unknown(self, keys: set[str]) -> list[str]:
        """Note targets and keepEnglish keys that match no message (renamed or mistyped)."""
        namespaces = {k.rsplit(".", i)[0] for k in keys for i in range(k.count(".") + 1)}
        bad = [t for t in self.notes if t not in keys and t not in namespaces]
        bad += [k for k in self.keep_english if k not in keys]
        return sorted(bad)


@dataclass
class Catalog:
    """en.json, the translations and the bookkeeping, as flat ``key -> text`` maps."""

    directory: Path
    source_tree: dict
    source: dict[str, str]
    values: dict[str, dict[str, str]]
    state: dict[str, dict[str, dict]]
    notes: Notes

    @classmethod
    def load(cls, directory: Path, languages: tuple[str, ...] = TARGET_LANGUAGES) -> Catalog:
        source_path = directory / SOURCE_FILE
        if not source_path.exists():
            raise FileNotFoundError(f"{source_path} not found (pass --messages-dir)")
        tree = _read_json(source_path, {})
        return cls(
            directory=directory,
            source_tree=tree,
            source=flatten(tree),
            values={lang: flatten(_read_json(directory / f"{lang}.json", {})) for lang in languages},
            state=_read_json(directory / STATE_FILE, {}),
            notes=Notes.load(directory / NOTES_FILE),
        )

    def status(self, key: str, lang: str) -> str:
        value = self.values[lang].get(key, "")
        if not value.strip():
            return MISSING
        record = self.state.get(key, {}).get(lang)
        if record is None or record.get("value") != digest(value):
            return MANUAL  # corrected by hand since (or written by hand to begin with)
        if record.get("source") == digest(self.source[key]):
            return MANUAL if record.get("manual") else CURRENT
        return MANUAL_OUTDATED if record.get("manual") else STALE

    def obsolete(self, lang: str) -> list[str]:
        return sorted(set(self.values[lang]) - set(self.source))

    def record(self, key: str, lang: str, *, manual: bool) -> None:
        entry = {"source": digest(self.source[key]), "value": digest(self.values[lang][key])}
        if manual:
            entry["manual"] = True
        self.state.setdefault(key, {})[lang] = entry

    def adopt_manual_edits(self) -> None:
        """Remember hand corrections, so a later change of the English is noticed."""
        for lang, values in self.values.items():
            for key, value in values.items():
                if key not in self.source or not value.strip():
                    continue
                record = self.state.get(key, {}).get(lang)
                if record is None or record.get("value") != digest(value):
                    self.record(key, lang, manual=True)

    def save(self) -> None:
        for lang, values in self.values.items():
            current = {k: v for k, v in values.items() if k in self.source}
            _write_json(self.directory / f"{lang}.json", nest_like(self.source_tree, current))
        # Records of languages not loaded this run (--language) are kept as they are.
        state = {
            key: dict(sorted(langs.items()))
            for key, langs in sorted(self.state.items())
            if key in self.source
        }
        _write_json(self.directory / STATE_FILE, state)


# --- translating ----------------------------------------------------------------------


@dataclass
class MessagesReport:
    planned: list[str] = field(default_factory=list)
    translated: int = 0
    failed: list[str] = field(default_factory=list)
    kept_english: int = 0
    manual_outdated: list[str] = field(default_factory=list)
    obsolete: list[str] = field(default_factory=list)
    unknown_notes: list[str] = field(default_factory=list)

    @property
    def problems(self) -> list[str]:
        """What ``--check`` fails on: anything a customer would see in English, or worse."""
        return (
            [f"needs translating - {line}" for line in self.planned]
            + [f"English changed after a hand correction - {line}" for line in self.manual_outdated]
            + [f"no longer in en.json - {line}" for line in self.obsolete]
            + [f"translator-notes.json names no message - {key}" for key in self.unknown_notes]
        )


def _context(key: str, text: str, notes: Notes) -> str:
    parts = [f'Interface text of the shop website (message "{key}").']
    if "{" in text:
        parts.append(
            "ICU message format: {name} is filled in by the program, # is the number in a "
            "plural, the words inside plural branches are translated."
        )
    parts += notes.for_key(key)
    return " ".join(parts)


def _work(catalog: Catalog, *, force: bool, include_manual: bool) -> tuple[dict, list[str]]:
    """``{key: [languages to translate]}`` and the outdated hand corrections left alone."""
    wanted: dict[str, list[str]] = {}
    outdated: list[str] = []
    for key in catalog.source:
        for lang in catalog.values:
            state = catalog.status(key, lang)
            redo = state in (MISSING, STALE) or (force and state == CURRENT)
            if state in (MANUAL, MANUAL_OUTDATED) and include_manual:
                redo = state == MANUAL_OUTDATED or force
            if redo:
                wanted.setdefault(key, []).append(lang)
            elif state == MANUAL_OUTDATED:
                outdated.append(f"{LANGUAGE_NAMES[lang]}: {key}")
    return wanted, outdated


def translate_messages(
    directory: Path | None = None,
    *,
    languages: tuple[str, ...] = TARGET_LANGUAGES,
    force: bool = False,
    include_manual: bool = False,
    dry_run: bool = False,
    translator: Translator | None = None,
) -> MessagesReport:
    """Bring ru.json / uk.json up to date with en.json. ``dry_run`` only reports (``--check``)."""
    catalog = Catalog.load(directory or default_messages_dir(), languages)
    report = MessagesReport(unknown_notes=catalog.notes.unknown(set(catalog.source)))
    for lang in languages:
        report.obsolete += [f"{LANGUAGE_NAMES[lang]}: {key}" for key in catalog.obsolete(lang)]

    if not dry_run:
        catalog.adopt_manual_edits()
    wanted, report.manual_outdated = _work(catalog, force=force, include_manual=include_manual)

    requests: list[TranslationRequest] = []
    for n, (key, langs) in enumerate(wanted.items()):
        text = catalog.source[key]
        if key in catalog.notes.keep_english:
            if not dry_run:
                for lang in langs:
                    catalog.values[lang][key] = text
                    catalog.record(key, lang, manual=False)
                report.kept_english += len(langs)
            else:
                report.planned += [f"{LANGUAGE_NAMES[lang]}: {key} (copy English)" for lang in langs]
            continue
        report.planned += [f"{LANGUAGE_NAMES[lang]}: {key}" for lang in langs]
        requests.append(
            TranslationRequest(
                id=f"m{n}",
                text=text,
                kind="short_ui_text" if len(text) <= SHORT_TEXT and "\n" not in text else "ui",
                context=_context(key, text, catalog.notes),
                languages=tuple(langs),
            )
        )

    if dry_run:
        return report

    keys = {f"m{n}": key for n, key in enumerate(wanted)}
    results = (translator or Translator()).translate(requests) if requests else {}
    for req in requests:
        key = keys[req.id]
        result = results.get(req.id)
        for lang in req.languages:
            value = result.values.get(lang) if result else None
            if not value:
                report.failed.append(f"{LANGUAGE_NAMES[lang]}: {key}")
                continue
            catalog.values[lang][key] = value
            catalog.record(key, lang, manual=False)
            report.translated += 1

    catalog.save()
    return report
