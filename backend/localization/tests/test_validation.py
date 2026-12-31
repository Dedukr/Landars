from django.test import SimpleTestCase

from localization.validation import tidy_translation, validate_translation


class ValidateTranslationTests(SimpleTestCase):
    def test_a_good_translation_passes(self):
        self.assertEqual(validate_translation("Beef pelmeni", "Пельмени с говядиной", "ru"), [])

    def test_placeholders_must_survive(self):
        issues = validate_translation(
            "Not available for %(holiday)s orders: %(products)s.",
            "Недоступно: %(products)s.",
            "ru",
        )
        self.assertTrue(any("%(holiday)s" in issue for issue in issues), issues)

    def test_tags_and_icu_arguments_must_survive(self):
        issues = validate_translation("Hi <b>{name}</b>", "Привет, имя", "ru")
        self.assertEqual(len(issues), 2, issues)

    def test_russian_plurals_need_four_categories(self):
        source = "{count, plural, one {# item} other {# items}}"
        short = "{count, plural, one {# товар} other {# товаров}}"
        full = "{count, plural, one {# товар} few {# товара} many {# товаров} other {# товара}}"
        self.assertTrue(validate_translation(source, short, "ru"))
        self.assertEqual(validate_translation(source, full, "ru"), [])

    def test_placeholders_repeated_in_more_plural_branches_are_fine(self):
        source = "{count, plural, one {Wait %(seconds)d second} other {Wait %(seconds)d seconds}}"
        target = (
            "{count, plural, one {Подождите %(seconds)d секунду} few {Подождите %(seconds)d "
            "секунды} many {Подождите %(seconds)d секунд} other {Подождите %(seconds)d секунды}}"
        )
        self.assertEqual(validate_translation(source, target, "ru"), [])

    def test_single_word_plural_branches_are_text_not_arguments(self):
        source = "{count, plural, one {item} other {items}} in {place}"
        target = "{count, plural, one {товар} few {товара} many {товаров} other {товара}} в {place}"
        self.assertEqual(validate_translation(source, target, "ru"), [])
        self.assertTrue(validate_translation(source, target.replace("{place}", "корзине"), "ru"))

    def test_a_lone_percent_sign_would_crash_formatting(self):
        source = "Save %(amount)s today"
        self.assertTrue(validate_translation(source, "Скидка 5% — %(amount)s", "ru"))
        self.assertEqual(validate_translation(source, "Скидка 5%% — %(amount)s", "ru"), [])

    def test_untranslated_or_identical_text_is_rejected(self):
        self.assertTrue(validate_translation("Fresh salads", "Fresh salads", "ru"))
        # A brand name alone is legitimately left as it is.
        self.assertEqual(
            validate_translation("Landar's Food", "Landar's Food", "ru", keep_as_is=("Landar's Food",)),
            [],
        )

    def test_line_structure_and_length_are_kept(self):
        self.assertTrue(validate_translation("Line one\nLine two", "Строка один строка два", "ru"))
        self.assertTrue(validate_translation("Beef", "Говядина высшего сорта", "ru", max_length=8))


class TidyTranslationTests(SimpleTestCase):
    def test_titles_lose_a_trailing_full_stop_and_wrapping_quotes(self):
        self.assertEqual(tidy_translation("Beef pelmeni", "«Пельмени с говядиной.»", "product_name"), "Пельмени с говядиной")

    def test_descriptions_keep_their_full_stop_and_source_whitespace(self):
        self.assertEqual(
            tidy_translation(" Tasty. ", "Вкусно.", "product_description"), " Вкусно. "
        )


class ScriptMixingTests(SimpleTestCase):
    def test_russian_letters_in_ukrainian_are_named_with_the_words(self):
        issues = validate_translation("Tasty dishes", "Вкусные страви", "uk")
        self.assertEqual(len(issues), 1, issues)
        self.assertIn("Russian letters in Ukrainian text: ы", issues[0])
        self.assertIn("Вкусные", issues[0])

    def test_each_foreign_letter_is_listed_once_and_capitals_count(self):
        issues = validate_translation("Eat well", "Ёжики ёлки съели ЭТО", "uk")
        self.assertEqual(len(issues), 1, issues)
        self.assertIn("Russian letters in Ukrainian text: ъ, э, ё (", issues[0])

    def test_ukrainian_letters_in_russian_are_named(self):
        issues = validate_translation("Our menu", "Наше меню і Їжа", "ru")
        self.assertEqual(len(issues), 1, issues)
        self.assertIn("Ukrainian letters in Russian text: і, ї", issues[0])

    def test_clean_texts_pass(self):
        self.assertEqual(validate_translation("Fresh dumplings", "Свіжі вареники з картоплею", "uk"), [])
        # ё is required in Russian, the apostrophe belongs to Ukrainian.
        self.assertEqual(validate_translation("Hedgehog cake", "Торт «Ёжик»", "ru"), [])
        self.assertEqual(validate_translation("Family", "Сім'я", "uk"), [])
        # Latin words and placeholders next to Cyrillic ones are fine.
        self.assertEqual(
            validate_translation("Order %(number)s from Landar's Food", "Заказ %(number)s от Landar's Food", "ru"),
            [],
        )

    def test_latin_lookalike_inside_a_cyrillic_word_is_caught(self):
        issues = validate_translation("Beef pelmeni", "Пeльмени с говядиной", "ru")  # Latin "e"
        self.assertEqual(len(issues), 1, issues)
        self.assertIn("mix Cyrillic and Latin", issues[0])
        self.assertIn("Пeльмени", issues[0])
