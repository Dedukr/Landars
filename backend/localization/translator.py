"""Machine translation with Claude: English -> Russian and Ukrainian, glossary-bound.

One request translates a batch of strings into both languages at once (the model sees
them side by side, which keeps a product's name, options and description consistent).
The answer is constrained to a JSON schema, every string is checked by
:mod:`localization.validation`, and a string that fails goes back to the model with the
reasons. A string that still fails after the retries is left out of the result: callers
keep the English text, so a bad translation never reaches a customer.

Nothing here touches the database; ``services.py`` decides what to translate and where it
goes. The client is injectable, which is how the tests run without the network.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

from django.conf import settings

from .glossary import glossary_prompt_block, keep_as_is
from .languages import TARGET_LANGUAGES
from .registry import KIND_GUIDE
from .validation import tidy_translation, validate_translation

logger = logging.getLogger("localization")

MAX_ITEMS_PER_REQUEST = 40
MAX_SOURCE_CHARS_PER_REQUEST = 12_000
MAX_RETRIES = 2
FALLBACK_BETA = "server-side-fallback-2026-07-01"

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "translations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "ru": {"type": "string"},
                    "uk": {"type": "string"},
                },
                "required": ["id", "ru", "uk"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["translations"],
    "additionalProperties": False,
}


class TranslationUnavailable(RuntimeError):
    """Translation is switched off or the API cannot be reached."""


@dataclass
class TranslationRequest:
    id: str
    text: str
    kind: str = "ui"
    context: str = ""
    max_length: int | None = None
    languages: tuple[str, ...] = TARGET_LANGUAGES


@dataclass
class TranslationResult:
    id: str
    values: dict[str, str] = field(default_factory=dict)
    issues: dict[str, list[str]] = field(default_factory=dict)


def _kind_lines() -> str:
    return "\n".join(f"- {kind}: {text}" for kind, text in KIND_GUIDE.items())


def build_system_prompt() -> str:
    return f"""You are the senior localisation editor of Landar's Food, a family business in Great Britain that cooks homemade Ukrainian, Slavic and European food (pelmeni, varenyky, salads, cakes, ready meals) and sells it online. Its customers are mostly Russian- and Ukrainian-speaking people living in the UK. You translate the English website into Russian (ru) and Ukrainian (uk) so that each reads as if it had been written by a native copywriter of that language.

How to translate:
1. Translate the meaning, not the words. Natural, warm, concise shop language; appetising where the English is.
2. Ukrainian must be genuine modern standard Ukrainian, translated from the English, never from your Russian version: no Russianisms, no surzhyk, no Russian letters (ы, э, ъ, ё). Russian must contain no Ukrainian letters (і, ї, є, ґ).
3. Dishes with an established Slavic name use that name. English glosses that exist only to explain a dish to English speakers are dropped: "Cheesecakes (Syrniki)" is simply "Сырники" / "Сирники", "Varenyky stuffed with Potato (dumplings)" is "Вареники с картофелем" / "Вареники з картоплею".
4. The glossary below is mandatory wherever a term applies.
5. The English source was typed by busy people: it may contain typos ("will" for "with"), stray capitals, missing spaces or odd punctuation. Translate what was meant and write it correctly. Titles use sentence case in Russian and Ukrainian (only the first word and proper names capitalised).
6. Never add facts and never drop any: ingredients, allergens, weights, quantities, storage, heating and safety instructions must all survive.
7. Keep the structure exactly: the same line breaks and paragraphs, bullet markers, emoji, numbers. Keep every placeholder untouched: {{name}}, {{count, plural, ...}}, %(name)s, %s, and tags such as <b>…</b> or <link>…</link> (translate the text between tags, never the tag names or placeholder names). In ICU plural messages give Russian and Ukrainian all four categories: one, few, many, other (# stands for the number). A placeholder that will be replaced by a name (a dish, a holiday, a product list) cannot be declined, so build the sentence around it in the nominative case, e.g. after a noun or in «quotes»: "%(holiday)s orders are closed" becomes: Заказы к празднику «%(holiday)s» закрыты.
8. Respect each item's kind and context:
{_kind_lines()}
9. If an item has "max_length", the translation must not be longer.
10. If an item comes with "previous_attempt" and "problems", your earlier translation was rejected for those reasons: fix them.
11. Return every item with its id unchanged, and nothing else.

{glossary_prompt_block()}"""


def _batches(requests: list[TranslationRequest]) -> list[list[TranslationRequest]]:
    batches: list[list[TranslationRequest]] = []
    current: list[TranslationRequest] = []
    size = 0
    for req in requests:
        length = len(req.text) + len(req.context)
        if current and (
            len(current) >= MAX_ITEMS_PER_REQUEST or size + length > MAX_SOURCE_CHARS_PER_REQUEST
        ):
            batches.append(current)
            current, size = [], 0
        current.append(req)
        size += length
    if current:
        batches.append(current)
    return batches


class Translator:
    def __init__(self, client=None, *, model: str | None = None, effort: str | None = None):
        self._client = client
        self.model = model or getattr(settings, "TRANSLATION_MODEL", "claude-sonnet-5-5")
        self.effort = effort or getattr(settings, "TRANSLATION_EFFORT", "high")
        self._system_prompt = build_system_prompt()
        self._keep = keep_as_is()

    # --- API -------------------------------------------------------------------------

    @property
    def client(self):
        if self._client is None:
            if not getattr(settings, "TRANSLATION_ENABLED", False):
                raise TranslationUnavailable(
                    "Automatic translation is off (set ANTHROPIC_API_KEY to turn it on)."
                )
            import anthropic

            # Few retries: the SDK takes Celery's soft time limit for a connection error and
            # would send (and pay for) the request again. The next sweep retries outages.
            self._client = anthropic.Anthropic(max_retries=1, timeout=600.0)
        return self._client

    def _call(self, items: list[dict]) -> dict[str, dict]:
        """One request: ``items`` (JSON-able dicts) -> ``{id: {"ru": ..., "uk": ...}}``."""
        payload = json.dumps({"items": items}, ensure_ascii=False, indent=1)
        with self.client.beta.messages.stream(
            model=self.model,
            max_tokens=64_000,
            betas=[FALLBACK_BETA],
            fallbacks="default",
            system=[
                {
                    "type": "text",
                    "text": self._system_prompt,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            output_config={
                "effort": self.effort,
                "format": {"type": "json_schema", "schema": RESPONSE_SCHEMA},
            },
            messages=[
                {
                    "role": "user",
                    "content": "Translate these items into Russian (ru) and Ukrainian (uk).\n\n"
                    + payload,
                }
            ],
        ) as stream:
            message = stream.get_final_message()

        if message.stop_reason == "refusal":
            details = getattr(message, "stop_details", None)
            raise TranslationUnavailable(f"The model declined the batch: {details}")
        if message.stop_reason == "max_tokens":
            raise _BatchTooLarge()
        text = next((b.text for b in message.content if b.type == "text"), "")
        data = json.loads(text)
        return {row["id"]: row for row in data.get("translations", [])}

    def _call_splitting(self, items: list[dict]) -> dict[str, dict]:
        try:
            return self._call(items)
        except _BatchTooLarge:
            if len(items) == 1:
                logger.error("translation: item %s does not fit one response", items[0]["id"])
                return {}
            middle = len(items) // 2
            return {
                **self._call_splitting(items[:middle]),
                **self._call_splitting(items[middle:]),
            }

    # --- public ----------------------------------------------------------------------

    def translate(self, requests: list[TranslationRequest]) -> dict[str, TranslationResult]:
        """Translate ``requests``; failed languages are absent from ``values``."""
        results = {req.id: TranslationResult(id=req.id) for req in requests}
        by_id = {req.id: req for req in requests}
        pending: dict[str, dict] = {req.id: {} for req in requests if req.text.strip()}

        # Empty sources translate to empty strings, no request needed.
        for req in requests:
            if not req.text.strip():
                results[req.id].values = {lang: "" for lang in req.languages}

        for attempt in range(MAX_RETRIES + 1):
            if not pending:
                break
            todo = [by_id[i] for i in pending]
            for batch in _batches(todo):
                items = [self._item(req, pending[req.id]) for req in batch]
                answers = self._call_splitting(items)
                for req in batch:
                    answer = answers.get(req.id)
                    self._accept(req, answer, results[req.id], pending)
            if pending and attempt < MAX_RETRIES:
                logger.info(
                    "translation: retrying %d item(s) that failed validation", len(pending)
                )

        for item_id, failures in pending.items():
            for lang, issues in failures.items():
                results[item_id].issues[lang] = issues.get("problems", [])
                logger.warning(
                    "translation: gave up on %s [%s]: %s", item_id, lang, issues.get("problems")
                )
        return results

    def _item(self, req: TranslationRequest, failures: dict) -> dict:
        item = {"id": req.id, "kind": req.kind, "text": req.text}
        if req.context:
            item["context"] = req.context
        if req.max_length:
            item["max_length"] = req.max_length
        if failures:
            item["previous_attempt"] = {lang: f["text"] for lang, f in failures.items()}
            item["problems"] = {lang: f["problems"] for lang, f in failures.items()}
        return item

    def _accept(self, req, answer, result: TranslationResult, pending: dict) -> None:
        failures = {}
        for lang in req.languages:
            if lang in result.values:
                continue
            raw = (answer or {}).get(lang, "") if answer else ""
            text = tidy_translation(req.text, raw, req.kind) if raw else ""
            problems = (
                validate_translation(
                    req.text,
                    text,
                    lang,
                    max_length=req.max_length,
                    keep_as_is=self._keep,
                )
                if answer
                else ["the item was missing from the answer"]
            )
            if problems:
                failures[lang] = {"text": text, "problems": problems}
            else:
                result.values[lang] = text
        if failures:
            pending[req.id] = failures
        else:
            pending.pop(req.id, None)


class _BatchTooLarge(Exception):
    pass
