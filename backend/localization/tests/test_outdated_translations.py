"""
A translation of old English must never reach a customer.

An ingredient or allergen changed in English while the Russian page keeps the old list is
a safety problem, so outdated machine text is blanked at once (English shows instead).
"""

from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings

from api.models import Product, ProductCategory
from localization import tasks
from localization.content import tr
from localization.models import TranslationRecord
from localization.services import (
    CURRENT,
    MANUAL,
    record_manual_edit,
    release_manual,
    translate_instances,
    translation_states,
)
from localization.tests.fakes import FakeTranslator

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "l10n-old"}}
PLAIN_STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


def translated_product():
    product = Product.objects.create(
        name="Beef pelmeni", base_price=Decimal("9.50"), description="Beef, flour."
    )
    product.categories.add(ProductCategory.objects.create(name="Pelmeni"))
    translate_instances([product], translator=FakeTranslator())
    product.refresh_from_db()
    return product


@override_settings(CACHES=LOCMEM, TRANSLATION_ENABLED=False)
class OutdatedTranslationsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.product = translated_product()

    def test_an_english_edit_shows_english_even_without_an_api_key(self):
        self.product.description = "Beef, flour. Contains nuts."
        self.product.save()
        self.product.refresh_from_db()
        for lang in ("ru", "uk"):
            self.assertEqual(tr(self.product, "description", lang), "Beef, flour. Contains nuts.")
        self.assertEqual(self.product.name_ru, "Перевод: Beef pelmeni")  # unchanged English

    def test_a_stale_copy_of_the_row_cannot_bring_the_old_text_back(self):
        old_copy = Product.objects.get(pk=self.product.pk)
        self.product.description = "Contains nuts."
        self.product.save()
        old_copy.description = "Contains nuts."
        old_copy.save()
        self.product.refresh_from_db()
        self.assertEqual(self.product.description_ru, "")

    def test_the_sweep_hides_outdated_text_after_a_bulk_update_without_an_api_key(self):
        Product.objects.filter(pk=self.product.pk).update(description="Contains nuts.")
        self.assertEqual(tasks.translate_stale_content_task(), {"skipped": "translation disabled"})
        self.product.refresh_from_db()
        self.assertEqual((self.product.description_ru, self.product.description_uk), ("", ""))

    def test_hand_written_text_is_kept(self):
        self.product.description_ru = "Говядина, мука."
        self.product.save()
        record_manual_edit(self.product, "description", "ru")
        self.product.description = "Contains nuts."
        self.product.save()
        self.product.refresh_from_db()
        self.assertEqual(self.product.description_ru, "Говядина, мука.")
        self.assertEqual(self.product.description_uk, "")

    def test_a_released_hand_edit_is_hidden_even_if_no_translation_follows(self):
        self.product.description_ru = "Говядина, мука."
        self.product.save()
        record_manual_edit(self.product, "description", "ru")
        Product.objects.filter(pk=self.product.pk).update(description="Contains nuts.")

        self.assertEqual(release_manual(self.product), 1)
        tasks.translate_stale_content_task()  # translation is off
        self.product.refresh_from_db()
        self.assertEqual(self.product.description_ru, "")

    def test_another_line_break_style_is_not_an_edit(self):
        Product.objects.filter(pk=self.product.pk).update(description="Beef.\nFlour.")
        self.product.refresh_from_db()
        translate_instances([self.product], translator=FakeTranslator())
        self.product.refresh_from_db()
        translated = self.product.description_ru
        self.product.description = "Beef.\r\nFlour."  # what a browser posts
        self.product.save()
        self.product.refresh_from_db()
        self.assertEqual(self.product.description_ru, translated)
        self.assertTrue(translated)

    def test_blanked_text_is_translated_again(self):
        self.product.description = "Contains nuts."
        self.product.save()
        translate_instances([self.product], translator=FakeTranslator())
        self.product.refresh_from_db()
        self.assertEqual(self.product.description_ru, "Перевод: Contains nuts.")
        self.assertEqual(translation_states(self.product)["description"]["ru"], CURRENT)


@override_settings(CACHES=LOCMEM, TRANSLATION_ENABLED=False, STORAGES=PLAIN_STORAGES)
class AdminFormTests(TestCase):
    def setUp(self):
        cache.clear()
        admin = get_user_model().objects.create_superuser(
            email="admin@example.com", password="Sup3rSecret!", first_name="Ad", surname="Min"
        )
        self.client.force_login(admin)
        self.product = translated_product()
        self.url = f"/admin/api/product/{self.product.pk}/change/"

    def open_form(self) -> dict:
        """What a browser would post back if nothing were touched (hidden fields included)."""
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        page = response.context["adminform"].form
        data = {}
        for bound in page:
            value = bound.value()
            if isinstance(value, bool):
                if value:
                    data[bound.html_name] = "on"
            elif bound.name != "image" and value is not None:
                data[bound.html_name] = value
            if bound.field.show_hidden_initial:
                self.assertIn(f'name="{bound.html_initial_name}"', response.content.decode())
                data[bound.html_initial_name] = "" if value is None else value
        for formset in response.context["inline_admin_formsets"]:
            for bound in formset.formset.management_form:
                data[bound.html_name] = bound.value()
            data[f"{formset.formset.prefix}-TOTAL_FORMS"] = formset.formset.initial_form_count()
        return data

    def post(self, data):
        response = self.client.post(self.url, data)
        if response.status_code != 302:
            self.fail(response.context["adminform"].form.errors)
        self.product.refresh_from_db()

    def test_an_untouched_old_form_neither_restores_nor_locks_the_old_translation(self):
        old_form = self.open_form()
        Product.objects.filter(pk=self.product.pk).update(description="Contains nuts.")
        self.product.refresh_from_db()
        translate_instances([self.product], translator=FakeTranslator())

        self.post({**old_form, "description": "Contains nuts.", "base_price": "11.00"})

        self.assertEqual(self.product.base_price, Decimal("11.00"))
        self.assertEqual(self.product.description_ru, "Перевод: Contains nuts.")
        self.assertFalse(TranslationRecord.objects.filter(is_manual=True).exists())

    def test_english_and_its_translation_typed_together_are_both_kept(self):
        form = self.open_form()
        self.post({**form, "description": "Contains nuts.", "description_ru": "Содержит орехи."})
        self.assertEqual(self.product.description_ru, "Содержит орехи.")
        self.assertEqual(translation_states(self.product)["description"]["ru"], MANUAL)
        self.assertEqual(self.product.description_uk, "")  # outdated, English shows


@override_settings(CACHES=LOCMEM, TRANSLATION_ENABLED=True)
class RetranslateSelectedTests(TestCase):
    def test_a_long_selection_runs_a_few_rows_at_a_time(self):
        pks = list(range(1, 26))
        with (
            patch("localization.tasks.translate_instances", side_effect=RuntimeError("API down")),
            patch("localization.tasks.translate_selected_task.delay") as delay,
        ):
            result = tasks.translate_selected_task("api.Product", pks)
        # A failed step does not cancel the rows after it.
        delay.assert_called_once_with("api.Product", pks[10:], include_manual=False)
        self.assertEqual(result, {"error": "RuntimeError", "left": 15})
