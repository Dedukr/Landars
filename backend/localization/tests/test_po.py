import gettext
import tempfile
from pathlib import Path

import polib
from django.conf import settings
from django.test import SimpleTestCase, override_settings

from localization.languages import TARGET_LANGUAGES
from localization.po import catalog_path, parse_plural_forms, translate_catalogs
from localization.tests.fakes import FakeTranslator
from localization.validation import PY_PLACEHOLDER, validate_translation

RU_PLURAL = (
    "nplurals=4; plural=(n % 1 == 0 && n % 10 == 1 && n % 100 != 11 ? 0 : n % 1 == 0 && "
    "n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? 1 : n % 1 == 0 && "
    "(n % 10 ==0 || (n % 10 >=5 && n % 10 <=9) || (n % 100 >=11 && n % 100 <=14 )) ? 2: 3);"
)


def write_catalog(root: Path, language: str, entries):
    po = polib.POFile()
    po.metadata = {"Content-Type": "text/plain; charset=UTF-8", "Plural-Forms": RU_PLURAL}
    for entry in entries:
        po.append(entry)
    path = root / language / "LC_MESSAGES" / "django.po"
    path.parent.mkdir(parents=True)
    po.save(str(path))
    return path


def plural_answer(item):
    if "plural" not in item["text"]:
        return {"ru": f"Перевод: {item['text']}", "uk": f"Переклад: {item['text']}"}
    forms = {
        "ru": ("секунду", "секунды", "секунд", "секунды"),
        "uk": ("секунду", "секунди", "секунд", "секунди"),
    }
    out = {}
    for lang, (one, few, many, other) in forms.items():
        verb = "Ждите" if lang == "ru" else "Чекайте"
        out[lang] = (
            "{count, plural, "
            f"one {{{verb} %(seconds)d {one}}} few {{{verb} %(seconds)d {few}}} "
            f"many {{{verb} %(seconds)d {many}}} other {{{verb} %(seconds)d {other}}}}}"
        )
    return out


class PluralFormsTests(SimpleTestCase):
    def test_all_four_russian_forms_are_read_in_plural_forms_order(self):
        forms = parse_plural_forms(
            "{count, plural, one {a {x}} few {b} many {c} other {d}}"
        )
        self.assertEqual(forms, {0: "a {x}", 1: "b", 2: "c", 3: "d"})

    def test_a_plural_missing_a_category_is_rejected(self):
        self.assertIsNone(parse_plural_forms("{count, plural, one {a} other {d}}"))
        self.assertIsNone(parse_plural_forms("just text"))


class TranslateCatalogsTests(SimpleTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        for lang in TARGET_LANGUAGES:
            write_catalog(
                self.root,
                lang,
                [
                    polib.POEntry(msgid="Cart is empty", occurrences=[("api/views.py", "1")]),
                    polib.POEntry(
                        msgid="Hello %(name)s,",
                        flags=["python-format"],
                        occurrences=[("templates/emails/password_reset.txt", "3")],
                    ),
                    polib.POEntry(
                        msgid="Wait %(seconds)d second",
                        msgid_plural="Wait %(seconds)d seconds",
                        msgstr_plural={0: "", 1: ""},
                        flags=["python-format"],
                    ),
                    polib.POEntry(msgid="Hand edited", msgstr="Исправлено вручную"),
                    polib.POEntry(msgid="Changed English", msgstr="Старое", flags=["fuzzy"]),
                ],
            )

    def test_fills_empty_and_fuzzy_entries_keeps_hand_edits_and_compiles(self):
        translator = FakeTranslator(plural_answer)
        with override_settings(LOCALE_PATHS=[str(self.root)]):
            report = translate_catalogs(translator=translator)
            po = polib.pofile(str(catalog_path("ru")))
            mo_path = catalog_path("ru").with_suffix(".mo")

        self.assertEqual(report.failed, [])
        sent = {item["text"] for batch in translator.calls for item in batch}
        self.assertNotIn("Hand edited", sent)
        entries = {e.msgid: e for e in po}
        self.assertEqual(entries["Hand edited"].msgstr, "Исправлено вручную")
        self.assertEqual(entries["Changed English"].msgstr, "Перевод: Changed English")
        self.assertNotIn("fuzzy", entries["Changed English"].flags)
        self.assertEqual(len(entries["Wait %(seconds)d second"].msgstr_plural), 4)

        catalog = gettext.GNUTranslations(open(mo_path, "rb"))
        self.assertEqual(catalog.gettext("Cart is empty"), "Перевод: Cart is empty")
        wait = "Wait %(seconds)d second", "Wait %(seconds)d seconds"
        self.assertEqual(catalog.ngettext(*wait, 1) % {"seconds": 1}, "Ждите 1 секунду")
        self.assertEqual(catalog.ngettext(*wait, 3) % {"seconds": 3}, "Ждите 3 секунды")
        self.assertEqual(catalog.ngettext(*wait, 5) % {"seconds": 5}, "Ждите 5 секунд")
        self.assertEqual(catalog.ngettext(*wait, 21) % {"seconds": 21}, "Ждите 21 секунду")

    def test_email_strings_are_sent_as_email_text_with_their_template(self):
        translator = FakeTranslator(plural_answer)
        with override_settings(LOCALE_PATHS=[str(self.root)]):
            translate_catalogs(translator=translator)
        items = {item["text"]: item for batch in translator.calls for item in batch}
        self.assertEqual(items["Hello %(name)s,"]["kind"], "email")
        self.assertIn("password reset", items["Hello %(name)s,"]["context"])
        self.assertEqual(items["Cart is empty"]["kind"], "server_message")


class ShippedCatalogsTests(SimpleTestCase):
    """The committed catalogues are usable: valid translations, compiled .mo in step."""

    def test_every_translation_keeps_its_placeholders_and_the_mo_matches(self):
        for lang in TARGET_LANGUAGES:
            path = Path(settings.LOCALE_PATHS[0]) / lang / "LC_MESSAGES" / "django.po"
            if not path.exists():
                continue
            po = polib.pofile(str(path))
            for entry in po.translated_entries():
                if entry.msgid_plural:
                    wanted = {m.group(0) for m in PY_PLACEHOLDER.finditer(entry.msgid_plural)}
                    self.assertEqual(len(entry.msgstr_plural), 4, entry.msgid)
                    for form in entry.msgstr_plural.values():
                        found = {m.group(0) for m in PY_PLACEHOLDER.finditer(form)}
                        self.assertEqual(found, wanted, (lang, entry.msgid, form))
                    continue
                problems = [
                    p
                    for p in validate_translation(entry.msgid, entry.msgstr, lang)
                    if "identical" not in p and "Cyrillic" not in p
                ]
                self.assertEqual(problems, [], (lang, entry.msgid, entry.msgstr))

            mo = path.with_suffix(".mo")
            self.assertTrue(mo.exists(), f"{mo} missing: run manage.py translate_po --compile-only")
            compiled = {(e.msgctxt, e.msgid): (e.msgstr, e.msgstr_plural) for e in polib.mofile(str(mo)) if e.msgid}
            source = {
                (e.msgctxt, e.msgid): (e.msgstr, e.msgstr_plural) for e in po.translated_entries()
            }
            self.assertEqual(compiled, source, f"{mo} is out of date: run translate_po --compile-only")
