"""The shared terminology every translation must follow (``glossary.json``)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

GLOSSARY_PATH = Path(__file__).with_name("glossary.json")


@lru_cache(maxsize=1)
def load_glossary() -> dict:
    with GLOSSARY_PATH.open(encoding="utf-8") as fh:
        return json.load(fh)


def keep_as_is() -> tuple[str, ...]:
    return tuple(load_glossary().get("keep_as_is", []))


def glossary_prompt_block() -> str:
    """The glossary rendered for the system prompt (stable text, so it caches)."""
    data = load_glossary()
    lines = ["English | Russian | Ukrainian | note"]
    for term in data.get("terms", []):
        note = term.get("note", "")
        lines.append(f"{term['en']} | {term['ru']} | {term['uk']} | {note}".rstrip(" |"))
    units = data.get("units", {})
    unit_line = ", ".join(f"{en} → {v['ru']} / {v['uk']}" for en, v in units.items())
    keep = ", ".join(data.get("keep_as_is", []))
    style = "\n".join(f"- {rule}" for rule in data.get("style", []))
    return (
        f"House style:\n{style}\n\n"
        "Terminology (mandatory; inflect for case and number as the sentence needs):\n"
        + "\n".join(lines)
        + f"\n\nUnits: {unit_line}.\nNever translate or transliterate: {keep}."
    )
