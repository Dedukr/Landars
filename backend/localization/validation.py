"""Deterministic checks a machine translation must pass before it is saved.

A translation that fails is sent back to the model with the reasons (see
``translator.py``); one that keeps failing is not saved at all, so the customer sees the
English original instead of a broken string. What is checked:

* placeholders survive exactly: ICU arguments (``{count}``, ``{name, plural, ...}``),
  Python/Django placeholders (``%(name)s``, ``%s``) and rich-text tags (``<b>…</b>``);
* ICU plurals carry every category Russian and Ukrainian need (one / few / many / other);
* the text is actually in the target language (Cyrillic, no letters of the other
  language - the classic artefact of a Ukrainian translation made from Russian);
* line structure and length limits are kept.
"""

from __future__ import annotations

import re
from collections import Counter

CYRILLIC = re.compile(r"[Ѐ-ӿ]")
LATIN_WORD = re.compile(r"[A-Za-z]{3,}")
PY_PLACEHOLDER = re.compile(r"%\((\w+)\)[sdif]|%[sdif]")
TAG = re.compile(r"<(/?)([A-Za-z][\w-]*)\b[^<>]*?(/?)>")
PLURAL_KEY = re.compile(r"(zero|one|two|few|many|other|=\d+)\s*\{")

WORD = re.compile(r"[^\W\d_]+")
LANGUAGE_NAMES = {"ru": "Russian", "uk": "Ukrainian", "en": "English"}
# Letters that exist in only one of the two languages: in the other they betray a text
# written from the wrong language (ё is required in Russian, so it is never flagged there).
FOREIGN_LETTERS = {
    "uk": (frozenset("ыэъё"), "Russian"),
    "ru": (frozenset("іїєґ"), "Ukrainian"),
}

PLURAL_CATEGORIES = {
    "en": {"one", "other"},
    "ru": {"one", "few", "many", "other"},
    "uk": {"one", "few", "many", "other"},
}


BRANCHING = ("plural", "select", "selectordinal")


def icu_arguments(text: str) -> list[tuple[str, str]]:
    """``[(name, kind)]`` of the ICU arguments in ``text``, nested branches included.

    The text of a plural / select branch (``one {# item}``) is a message, not an argument:
    only ``{name}`` and ``{name, type ...}`` count.
    """
    found: list[tuple[str, str]] = []
    i = 0
    while i < len(text):
        if text[i] != "{":
            i += 1
            continue
        head = re.match(r"\{\s*([A-Za-z_]\w*)\s*(\}|,\s*(\w+))", text[i:])
        if not head:
            i += 1
            continue
        name, kind = head.group(1), head.group(3) or "arg"
        found.append((name, kind))
        body = _blocks_after(text, i)
        if kind in BRANCHING:
            for branch in top_level_branches(body, any_key=kind != "plural").values():
                found += icu_arguments(branch)
        i += len(body) + 2
    return found


def top_level_branches(body: str, *, any_key: bool = False) -> dict[str, str]:
    """``{key: message}`` of a plural (or, with ``any_key``, select) argument body."""
    key_re = r"([\w-]+|=\d+)\s*$" if any_key else r"(zero|one|two|few|many|other|=\d+)\s*$"
    branches: dict[str, str] = {}
    depth, start, key = 0, 0, None
    for i, ch in enumerate(body):
        if ch == "{":
            if depth == 0:
                found = re.search(key_re, body[:i])
                key = found.group(1) if found else None
                start = i + 1
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and key:
                branches[key] = body[start:i]
                key = None
    return branches


def placeholder_signature(text: str) -> dict[str, Counter]:
    """Everything in ``text`` that must appear unchanged in a translation."""
    return {
        "icu": Counter(f"{name}:{kind}" for name, kind in icu_arguments(text)),
        "python": Counter(m.group(0) for m in PY_PLACEHOLDER.finditer(text)),
        "tags": Counter(
            f"{'/' if closing else ''}{name}{'/' if self_closing else ''}"
            for closing, name, self_closing in TAG.findall(text)
        ),
    }


HAS_ICU_BRANCHES = re.compile(r"\{\s*[A-Za-z_]\w*\s*,\s*(plural|select|selectordinal)\s*,")


def placeholder_issues(source: str, target: str) -> list[str]:
    src = placeholder_signature(source)
    dst = placeholder_signature(target)
    if HAS_ICU_BRANCHES.search(source):
        # Each plural / select branch repeats its placeholders and Russian has more
        # branches than English: what must match is *which* placeholders appear.
        src = {key: Counter(set(counter)) for key, counter in src.items()}
        dst = {key: Counter(set(counter)) for key, counter in dst.items()}
    issues = []
    labels = {
        "icu": "ICU placeholders",
        "python": "%-placeholders",
        "tags": "tags",
    }
    for key, label in labels.items():
        if src[key] != dst[key]:
            missing = sorted((src[key] - dst[key]).elements())
            extra = sorted((dst[key] - src[key]).elements())
            detail = []
            if missing:
                detail.append("missing " + ", ".join(missing))
            if extra:
                detail.append("unexpected " + ", ".join(extra))
            issues.append(f"{label} differ from the source ({'; '.join(detail)})")
    return issues


def _blocks_after(text: str, start: int) -> str:
    """The body of the brace block opened at ``text[start] == '{'`` (without the braces)."""
    depth = 0
    for i in range(start, len(text)):
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1 : i]
    return text[start + 1 :]


def _top_level_plural_keys(body: str) -> set[str]:
    """Branch keys (``one``, ``few``, ``=0``...) directly inside a plural argument body."""
    keys = set()
    depth = 0
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "{":
            if depth == 0:
                match = re.search(r"(zero|one|two|few|many|other|=\d+)\s*$", body[:i])
                if match:
                    keys.add(match.group(1))
            depth += 1
        elif ch == "}":
            depth -= 1
        i += 1
    return keys


def icu_plural_issues(target: str, language: str) -> list[str]:
    required = PLURAL_CATEGORIES.get(language)
    if not required:
        return []
    issues = []
    for match in re.finditer(r"\{\s*([A-Za-z_]\w*)\s*,\s*plural\s*,", target):
        body = _blocks_after(target, match.start())
        keys = {k for k in _top_level_plural_keys(body) if not k.startswith("=")}
        missing = required - keys
        if missing:
            issues.append(
                f"plural '{match.group(1)}' lacks categories {sorted(missing)} "
                f"(Russian/Ukrainian need one, few, many, other)"
            )
    return issues


def script_mixing_issues(target: str, language: str) -> list[str]:
    """
    Letters that belong to the *other* Cyrillic language: the tell-tale sign of a
    Ukrainian text written from a Russian one (or the reverse).

    Also catches words that mix Cyrillic and Latin letters ("пeльмени" with a Latin "e"):
    they look right on screen but break search and screen readers.

    Returns one human-readable issue per problem found (empty list = clean).
    """
    issues: list[str] = []
    foreign = FOREIGN_LETTERS.get(language)
    if foreign:
        letters, other_language = foreign
        found = sorted({ch.lower() for ch in target if ch.lower() in letters})
        if found:
            words = sorted({w for w in WORD.findall(target) if any(c.lower() in letters for c in w)})
            issues.append(
                f"{other_language} letters in {LANGUAGE_NAMES[language]} text: {', '.join(found)} "
                f"(in: {', '.join(words[:5])}); write these words the {LANGUAGE_NAMES[language]} way"
            )
    mixed = sorted({w for w in WORD.findall(target) if CYRILLIC.search(w) and re.search(r"[A-Za-z]", w)})
    if mixed:
        issues.append(
            f"words mix Cyrillic and Latin letters: {', '.join(mixed[:5])}; "
            "type every letter of a word in one alphabet"
        )
    return issues


def needs_cyrillic(source: str, keep_as_is: tuple[str, ...] = ()) -> bool:
    """True when ``source`` has real words to translate (not just a brand, number or unit)."""
    stripped = source
    for term in keep_as_is:
        stripped = stripped.replace(term, " ")
    stripped = PY_PLACEHOLDER.sub(" ", stripped)
    stripped = re.sub(r"\{[^{}]*\}", " ", stripped)
    stripped = TAG.sub(" ", stripped)
    words = LATIN_WORD.findall(stripped)
    units = {"ml", "kg", "pcs", "VAT"}
    return any(w not in units for w in words)


def validate_translation(
    source: str,
    target: str,
    language: str,
    *,
    max_length: int | None = None,
    keep_as_is: tuple[str, ...] = (),
) -> list[str]:
    """Every reason ``target`` is not an acceptable ``language`` translation of ``source``."""
    if not source.strip():
        return [] if not target.strip() else ["the source is empty, the translation must be too"]
    if not target.strip():
        return ["the translation is empty"]

    issues: list[str] = []
    issues += placeholder_issues(source, target)
    issues += icu_plural_issues(target, language)
    issues += script_mixing_issues(target, language)

    if PY_PLACEHOLDER.search(source) and "%" in PY_PLACEHOLDER.sub("", target).replace("%%", ""):
        # The program fills placeholders with "%": a lone "%" would crash that.
        issues.append('a lone "%" sign breaks this message: write "%%" for a percent sign')

    if needs_cyrillic(source, keep_as_is) and not CYRILLIC.search(target):
        issues.append("the translation contains no Cyrillic text: it was not translated")

    if source.count("\n") != target.count("\n"):
        issues.append(
            f"line breaks differ (source has {source.count(chr(10))}, translation has "
            f"{target.count(chr(10))}): keep the same lines and paragraphs"
        )

    if max_length is not None and len(target) > max_length:
        issues.append(f"too long: {len(target)} characters, the limit is {max_length}")

    if target.strip() == source.strip() and needs_cyrillic(source, keep_as_is):
        issues.append("the translation is identical to the English source")
    return issues


def tidy_translation(source: str, target: str, kind: str) -> str:
    """
    Cosmetic fixes that need no second opinion: the source's surrounding whitespace, no
    trailing full stop on titles and labels, no smart-quote wrapping the whole string.
    """
    core = target.strip()
    if len(core) >= 2 and core[0] in "\"'«„“" and core[-1] in "\"'»“”" and not (
        source.strip()[:1] in "\"'«„“"
    ):
        core = core[1:-1].strip()
    if kind in {"product_name", "option_value", "option_heading", "category_name",
                "shop_section_name", "holiday_name"}:
        if core.endswith(".") and not source.strip().endswith(".") and not core.endswith("..."):
            core = core[:-1].rstrip()
    lead = source[: len(source) - len(source.lstrip())]
    trail = source[len(source.rstrip()) :]
    return f"{lead}{core}{trail}"
