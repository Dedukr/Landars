from decimal import Decimal
from unittest.mock import patch

from django.contrib.contenttypes.models import ContentType
from django.test import TestCase, override_settings

from api.models import Product, ProductCategory
from localization.models import TranslationRecord, source_hash
from localization.services import (
    CURRENT,
    MANUAL,
    MANUAL_OUTDATED,
    MISSING,
    STALE,
    record_manual_edit,
    release_manual,
    translate_instances,
    translation_states,
)
from localization.tests.fakes import FakeTranslator

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "l10n"}}


def make_product(name="Beef pelmeni", **kwargs):
    kwargs.setdefault("base_price", Decimal("9.50"))
    kwargs.setdefault("description", "Hand-made, 500 g.")
    return Product.objects.create(name=name, **kwargs)


@override_settings(CACHES=LOCMEM, TRANSLATION_ENABLED=False)
class TranslateInstancesTests(TestCase):
    def test_translates_every_field_and_remembers_the_english_it_came_from(self):
        product = make_product(filling="Beef")
        report = translate_instances([product], translator=FakeTranslator())
        product.refresh_from_db()

        self.assertEqual(product.name_ru, "Перевод: Beef pelmeni")
        self.assertEqual(product.name_uk, "Переклад: Beef pelmeni")
        self.assertEqual(product.filling_ru, "Перевод: Beef")
        self.assertEqual(product.size_ru, "")  # empty English stays empty
        self.assertEqual(report.failed, [])
        record = TranslationRecord.objects.get(object_id=product.pk, field="name", language="ru")
        self.assertEqual(record.source_hash, source_hash("Beef pelmeni"))
        self.assertFalse(record.is_manual)
        self.assertEqual(record.translated_by, "fake-model")
        self.assertEqual(translation_states(product)["name"], {"ru": CURRENT, "uk": CURRENT})

    def test_one_call_carries_context_for_the_translator(self):
        cat = ProductCategory.objects.create(name="Pelmeni")
        product = make_product()
        product.categories.add(cat)
        translator = FakeTranslator()
        translate_instances([product], translator=translator)
        item = next(i for i in translator.calls[0] if i["text"] == "Beef pelmeni")
        self.assertEqual(item["kind"], "product_name")
        self.assertIn("Pelmeni", item["context"])

    def test_an_english_edit_makes_the_translation_stale_and_it_is_redone(self):
        product = make_product()
        translate_instances([product], translator=FakeTranslator())
        Product.objects.filter(pk=product.pk).update(name="Pork pelmeni")
        product.refresh_from_db()
        self.assertEqual(translation_states(product)["name"]["ru"], STALE)

        translator = FakeTranslator()
        translate_instances([product], translator=translator)
        product.refresh_from_db()
        self.assertEqual(product.name_ru, "Перевод: Pork pelmeni")
        # Only the changed field was sent again.
        self.assertEqual([i["text"] for i in translator.calls[0]], ["Pork pelmeni"])

    def test_a_hand_edit_is_never_overwritten_until_released(self):
        product = make_product()
        product.name_ru = "Пельмени говяжьи"
        product.save()
        record_manual_edit(product, "name", "ru")

        translate_instances([product], force=True, translator=FakeTranslator())
        product.refresh_from_db()
        self.assertEqual(product.name_ru, "Пельмени говяжьи")
        self.assertEqual(product.name_uk, "Переклад: Beef pelmeni")
        self.assertEqual(translation_states(product)["name"]["ru"], MANUAL)

        Product.objects.filter(pk=product.pk).update(name="Pork pelmeni")
        product.refresh_from_db()
        self.assertEqual(translation_states(product)["name"]["ru"], MANUAL_OUTDATED)
        translate_instances([product], translator=FakeTranslator())
        product.refresh_from_db()
        self.assertEqual(product.name_ru, "Пельмени говяжьи")

        release_manual(product)
        translate_instances([product], include_manual=True, translator=FakeTranslator())
        product.refresh_from_db()
        self.assertEqual(product.name_ru, "Перевод: Pork pelmeni")

    def test_text_typed_outside_the_system_counts_as_a_hand_edit(self):
        product = make_product(name_ru="Импортировано")
        self.assertEqual(translation_states(product)["name"]["ru"], MANUAL)
        translate_instances([product], translator=FakeTranslator())
        product.refresh_from_db()
        self.assertEqual(product.name_ru, "Импортировано")

    def test_emptied_english_clears_the_translations(self):
        product = make_product()
        translate_instances([product], translator=FakeTranslator())
        Product.objects.filter(pk=product.pk).update(description="")
        product.refresh_from_db()
        translate_instances([product], translator=FakeTranslator())
        product.refresh_from_db()
        self.assertEqual((product.description_ru, product.description_uk), ("", ""))
        self.assertFalse(
            TranslationRecord.objects.filter(object_id=product.pk, field="description").exists()
        )

    def test_an_answer_for_english_that_changed_meanwhile_is_dropped(self):
        product = make_product()

        def edit_while_translating(item):
            Product.objects.filter(pk=product.pk).update(name="Renamed meanwhile")
            return {"ru": "Перевод старого", "uk": "Переклад старого"}

        translate_instances([product], translator=FakeTranslator(edit_while_translating))
        product.refresh_from_db()
        self.assertEqual(product.name_ru, "")
        self.assertEqual(translation_states(product)["name"]["ru"], MISSING)

    def test_a_translation_that_keeps_failing_validation_is_not_saved(self):
        product = make_product()
        translator = FakeTranslator(lambda item: {"ru": item["text"], "uk": item["text"]})
        report = translate_instances([product], translator=translator)
        product.refresh_from_db()
        self.assertEqual(product.name_ru, "")  # the customer sees English instead
        self.assertTrue(report.failed)
        self.assertEqual(len(translator.calls), 3)  # first try + two retries
        retry = translator.calls[1][0]
        self.assertIn("problems", retry)
        self.assertIn("previous_attempt", retry)

    def test_dry_run_plans_without_calling_anyone(self):
        product = make_product()
        report = translate_instances([product], dry_run=True)
        self.assertTrue(any(":name_ru" in p for p in report.planned))
        product.refresh_from_db()
        self.assertEqual(product.name_ru, "")


@override_settings(CACHES=LOCMEM)
class SaveQueuesTranslationTests(TestCase):
    @override_settings(TRANSLATION_ENABLED=True)
    def test_saving_english_queues_one_task_after_commit(self):
        with patch("localization.tasks.translate_object_task.delay") as delay:
            with self.captureOnCommitCallbacks(execute=True):
                product = make_product()
        delay.assert_called_once_with("api.Product", product.pk)

    @override_settings(TRANSLATION_ENABLED=True)
    def test_saves_that_touch_no_english_text_queue_nothing(self):
        product = make_product()
        with patch("localization.tasks.translate_object_task.delay") as delay:
            with self.captureOnCommitCallbacks(execute=True):
                product.save(update_fields=["base_price"])
        delay.assert_not_called()

    @override_settings(TRANSLATION_ENABLED=False)
    def test_nothing_is_queued_without_an_api_key(self):
        with patch("localization.tasks.translate_object_task.delay") as delay:
            with self.captureOnCommitCallbacks(execute=True):
                make_product()
        delay.assert_not_called()

    def test_records_point_at_the_right_model(self):
        product = make_product(name_uk="Пельмені")
        record_manual_edit(product, "name", "uk")
        record = TranslationRecord.objects.get()
        self.assertEqual(record.content_type, ContentType.objects.get_for_model(Product))
