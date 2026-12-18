import json
import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase

from localization.frontend_messages import (
    CURRENT,
    MANUAL,
    MANUAL_OUTDATED,
    MISSING,
    STALE,
    STATE_FILE,
    Catalog,
    translate_messages,
)
from localization.tests.fakes import FakeTranslator

EN = {
    "cart": {
        "title": "Your basket",
        "items": "{count, plural, one {# item} other {# items}}",
        "summary": {"homeText": "A {fee} delivery fee applies.\nFree over {threshold}."},
    },
    "footer": {"brand": "Landar's Food"},
    "shop": {"showing": "Showing <b>{shown}</b> of {total}"},
}

PLURALS = {
    "ru": "{count, plural, one {# товар} few {# товара} many {# товаров} other {# товара}}",
    "uk": "{count, plural, one {# товар} few {# товари} many {# товарів} other {# товару}}",
}


def answer(item):
    if "plural" in item["text"]:
        return dict(PLURALS)
    return {"ru": f"Перевод: {item['text']}", "uk": f"Переклад: {item['text']}"}


class FrontendMessagesTests(SimpleTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.write("en.json", EN)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, data):
        (self.dir / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")

    def read(self, name):
        return json.loads((self.dir / name).read_text("utf-8"))

    def run_translator(self, translator=None, **kwargs):
        translator = translator or FakeTranslator(answer)
        return translator, translate_messages(self.dir, translator=translator, **kwargs)

    def test_translates_everything_once_in_the_order_of_en_json(self):
        translator, report = self.run_translator()

        self.assertEqual(report.translated, 10)
        self.assertEqual(report.failed, [])
        ru = self.read("ru.json")
        self.assertEqual(list(ru), ["cart", "footer", "shop"])
        self.assertEqual(list(ru["cart"]), ["title", "items", "summary"])
        self.assertEqual(ru["cart"]["items"], PLURALS["ru"])
        self.assertEqual(self.read("uk.json")["cart"]["title"], "Переклад: Your basket")
        # The brand alone has nothing to translate: an identical answer is accepted.
        self.assertIn("Landar's Food", ru["footer"]["brand"])

        # Nothing changed: a second run sends nothing.
        translator2, report2 = self.run_translator()
        self.assertEqual(translator2.calls, [])
        self.assertEqual(report2.translated, 0)

    def test_items_carry_the_key_kind_and_icu_hint(self):
        translator, _ = self.run_translator()
        items = {item["text"]: item for batch in translator.calls for item in batch}
        title = items["Your basket"]
        self.assertEqual(title["kind"], "short_ui_text")
        self.assertIn('"cart.title"', title["context"])
        self.assertIn("ICU message format", items[EN["cart"]["items"]]["context"])
        self.assertEqual(items[EN["cart"]["summary"]["homeText"]]["kind"], "ui")

    def test_notes_reach_the_model_for_the_key_and_its_namespaces(self):
        self.write(
            "translator-notes.json",
            {"notes": {"cart": "Basket page.", "cart.summary.homeText": "Keep the line break."}},
        )
        translator, _ = self.run_translator()
        items = {item["text"]: item for batch in translator.calls for item in batch}
        context = items[EN["cart"]["summary"]["homeText"]]["context"]
        self.assertLess(context.index("Basket page."), context.index("Keep the line break."))
        self.assertNotIn("Basket page.", items["Landar's Food"]["context"])

    def test_a_changed_english_text_is_translated_again(self):
        self.run_translator()
        changed = json.loads(json.dumps(EN))
        changed["cart"]["title"] = "Your shopping basket"
        self.write("en.json", changed)

        self.assertEqual(Catalog.load(self.dir).status("cart.title", "ru"), STALE)
        translator, report = self.run_translator()

        self.assertEqual([i["text"] for b in translator.calls for i in b], ["Your shopping basket"])
        self.assertEqual(self.read("ru.json")["cart"]["title"], "Перевод: Your shopping basket")
        self.assertEqual(Catalog.load(self.dir).status("cart.title", "ru"), CURRENT)

    def test_hand_corrections_are_kept_and_flagged_when_the_english_changes(self):
        self.run_translator()
        ru = self.read("ru.json")
        ru["cart"]["title"] = "Ваша корзина"
        self.write("ru.json", ru)

        translator, _ = self.run_translator(force=True)
        self.assertEqual(self.read("ru.json")["cart"]["title"], "Ваша корзина")
        self.assertEqual(Catalog.load(self.dir).status("cart.title", "ru"), MANUAL)
        # --force still translates the Ukrainian line, which nobody corrected.
        forced = [(i["text"], i.get("problems")) for b in translator.calls for i in b]
        self.assertIn(("Your basket", None), forced)

        changed = json.loads(json.dumps(EN))
        changed["cart"]["title"] = "Basket"
        self.write("en.json", changed)
        self.assertEqual(Catalog.load(self.dir).status("cart.title", "ru"), MANUAL_OUTDATED)

        _, report = self.run_translator()
        self.assertEqual(self.read("ru.json")["cart"]["title"], "Ваша корзина")
        self.assertEqual(report.manual_outdated, ["Russian: cart.title"])
        self.assertEqual(self.read("uk.json")["cart"]["title"], "Переклад: Basket")

        _, report = self.run_translator(include_manual=True)
        self.assertEqual(self.read("ru.json")["cart"]["title"], "Перевод: Basket")
        self.assertEqual(report.manual_outdated, [])

    def test_a_failing_answer_is_not_saved(self):
        def latin_plural(item):
            out = answer(item)
            if "plural" in item["text"]:
                out["uk"] = item["text"]  # English, and only two plural forms
            return out

        _, report = self.run_translator(FakeTranslator(latin_plural))
        self.assertEqual(report.failed, ["Ukrainian: cart.items"])
        self.assertNotIn("items", self.read("uk.json")["cart"])
        self.assertEqual(Catalog.load(self.dir).status("cart.items", "uk"), MISSING)
        self.assertEqual(self.read("ru.json")["cart"]["items"], PLURALS["ru"])

    def test_keep_english_obsolete_keys_and_unknown_notes(self):
        self.write(
            "translator-notes.json",
            {"notes": {"cart.gone": "Old note."}, "keepEnglish": ["footer.brand"]},
        )
        self.write("ru.json", {"cart": {"removed": "Удалено"}})
        translator, report = self.run_translator()

        sent = [i["text"] for b in translator.calls for i in b]
        self.assertNotIn("Landar's Food", sent)
        self.assertEqual(report.kept_english, 2)
        self.assertEqual(self.read("uk.json")["footer"]["brand"], "Landar's Food")
        self.assertEqual(report.obsolete, ["Russian: cart.removed"])
        self.assertNotIn("removed", self.read("ru.json")["cart"])
        self.assertEqual(report.unknown_notes, ["cart.gone"])
        self.assertNotIn("cart.removed", self.read(STATE_FILE))

    def test_dry_run_changes_nothing_and_lists_the_problems(self):
        self.write("ru.json", {"cart": {"title": "Ваша корзина", "removed": "x"}})
        before = (self.dir / "ru.json").read_text("utf-8")

        _, report = self.run_translator(dry_run=True)

        self.assertEqual((self.dir / "ru.json").read_text("utf-8"), before)
        self.assertFalse((self.dir / STATE_FILE).exists())
        self.assertIn("Ukrainian: cart.title", report.planned)
        self.assertNotIn("Russian: cart.title", report.planned)  # written by hand
        self.assertTrue(any("cart.removed" in p for p in report.problems))

    def test_one_language_keeps_the_other_languages_records(self):
        self.run_translator()
        uk_state = {k: v["uk"] for k, v in self.read(STATE_FILE).items()}
        changed = json.loads(json.dumps(EN))
        changed["cart"]["title"] = "Basket"
        self.write("en.json", changed)

        self.run_translator(languages=("ru",))

        state = self.read(STATE_FILE)
        self.assertEqual({k: v["uk"] for k, v in state.items()}, uk_state)
        self.assertEqual(Catalog.load(self.dir).status("cart.title", "uk"), STALE)

    def test_check_command(self):
        with self.assertRaises(CommandError):
            call_command("translate_messages", "--check", "--messages-dir", str(self.dir),
                         stdout=StringIO())
        self.run_translator()
        out = StringIO()
        call_command("translate_messages", "--check", "--messages-dir", str(self.dir), stdout=out)
        self.assertIn("up to date", out.getvalue())
