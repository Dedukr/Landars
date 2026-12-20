"""
The catch-up sweep must make progress and stop paying for the same work.

Regression for the loop of 18-20 Dec 2026: the sweep translated every product before
saving any of them, Celery's time limit killed it first, and each run re-sent the same
218 products to the API.
"""

from decimal import Decimal
from unittest.mock import patch

import anthropic
import httpx2
from celery.exceptions import SoftTimeLimitExceeded
from django.core.cache import cache
from django.test import TestCase, override_settings

from api.models import Product
from localization import tasks
from localization.services import _cooldown_key, _inflight_key, sweep, translate_instances
from localization.tests.fakes import FakeTranslator, cyrillic_echo
from localization.translator import TranslationUnavailable, Translator

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "l10n-sweep"}}


def make_products(count: int) -> list[Product]:
    # Name only: description and the rest stay empty, so each product is one request item.
    return [
        Product.objects.create(name=f"Pelmeni {i}", base_price=Decimal("9.50"), description="")
        for i in range(count)
    ]


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@override_settings(CACHES=LOCMEM, TRANSLATION_ENABLED=False)
@patch("localization.translator.MAX_ITEMS_PER_REQUEST", 2)
class SavesAsItGoesTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_each_batch_is_saved_before_the_next_one_runs(self):
        products = make_products(4)
        translator = FakeTranslator()
        calls = {"n": 0}

        def second_batch_fails(items):
            calls["n"] += 1
            if calls["n"] == 2:
                raise TranslationUnavailable("API went away")
            return FakeTranslator._call(translator, items)

        translator._call = second_batch_fails
        with self.assertRaises(TranslationUnavailable):
            translate_instances(products, translator=translator)

        saved = [p for p in Product.objects.filter(pk__in=[p.pk for p in products]) if p.name_ru]
        self.assertEqual(len(saved), 2)  # the first batch survived the failure of the second

    def test_storefront_caches_drop_even_when_a_later_batch_fails(self):
        products = make_products(4)
        translator = FakeTranslator()
        calls = {"n": 0}

        def second_batch_fails(items):
            calls["n"] += 1
            if calls["n"] == 2:
                raise TranslationUnavailable("API went away")
            return FakeTranslator._call(translator, items)

        translator._call = second_batch_fails
        with patch("localization.services._invalidate_storefront_caches") as invalidate:
            with self.assertRaises(TranslationUnavailable):
                translate_instances(products, translator=translator)
        invalidate.assert_called_once()


@override_settings(CACHES=LOCMEM, TRANSLATION_ENABLED=False)
@patch("localization.translator.MAX_ITEMS_PER_REQUEST", 2)
class TimeBudgetTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_sweep_stops_at_its_budget_and_the_next_run_finishes_without_repeats(self):
        products = make_products(6)  # three batches of two
        clock = FakeClock()

        def slow(item):
            clock.now += 50  # every item takes 50 s of the budget
            return cyrillic_echo(item)

        translator = FakeTranslator(slow)
        with patch("localization.services.time.monotonic", clock):
            first = sweep(translator=translator, time_budget=150, models=["Product"])
            self.assertEqual(len(translator.calls), 2)  # 0 s and 100 s start; 200 s is over budget
            self.assertEqual(first.translated, 8)  # 4 products x ru/uk
            self.assertEqual(first.deferred, 2)

            second = sweep(translator=translator, time_budget=150, models=["Product"])

        self.assertEqual(second.deferred, 0)
        sent = [item["id"] for batch in translator.calls for item in batch]
        self.assertEqual(len(sent), len(set(sent)))  # nothing paid for twice
        self.assertEqual(len(sent), 6)
        for product in Product.objects.filter(pk__in=[p.pk for p in products]):
            self.assertTrue(product.name_ru and product.name_uk)

    def test_the_first_batch_always_runs_so_every_sweep_makes_progress(self):
        make_products(2)
        translator = FakeTranslator()
        with patch("localization.services.time.monotonic", FakeClock()):
            report = sweep(translator=translator, time_budget=0, models=["Product"])
        self.assertEqual(len(translator.calls), 1)
        self.assertEqual(report.translated, 4)


@override_settings(CACHES=LOCMEM, TRANSLATION_ENABLED=False)
class FailureCooldownTests(TestCase):
    def setUp(self):
        cache.clear()

    @staticmethod
    def untranslated(item):
        return {"ru": item["text"], "uk": item["text"]}  # fails validation every time

    def test_an_item_that_keeps_failing_is_not_resent_until_its_english_changes(self):
        (product,) = make_products(1)
        translator = FakeTranslator(self.untranslated)

        first = sweep(translator=translator, models=["Product"])
        self.assertEqual(len(translator.calls), 3)  # first try + two retries
        self.assertTrue(first.failed)

        again = sweep(translator=translator, models=["Product"])
        self.assertEqual(len(translator.calls), 3)  # cooling down: no request at all
        self.assertEqual(again.cooling_down, 1)

        Product.objects.filter(pk=product.pk).update(name="Pelmeni, renamed")
        sweep(translator=translator, models=["Product"])
        self.assertEqual(len(translator.calls), 6)  # new English, new attempt

    def test_force_ignores_the_cooldown(self):
        (product,) = make_products(1)
        translator = FakeTranslator(self.untranslated)
        translate_instances([product], translator=translator)
        translate_instances([product], translator=translator, force=True)
        self.assertEqual(len(translator.calls), 6)

    def test_a_successful_item_is_not_cooled_down(self):
        (product,) = make_products(1)
        translate_instances([product], translator=FakeTranslator())
        key = f"api.Product:{product.pk}:name"
        self.assertIsNone(cache.get(_cooldown_key(key, product.name)))
        self.assertIsNone(cache.get(_inflight_key(key, product.name)))  # finished: no longer in flight

    def test_a_batch_that_never_finishes_twice_is_cooled_down(self):
        (product,) = make_products(1)
        calls = {"n": 0}

        class Killed(Exception):
            pass

        translator = FakeTranslator()

        def killed(items):
            calls["n"] += 1
            raise Killed()  # stands in for SoftTimeLimitExceeded mid-request

        translator._call = killed
        for _ in range(2):
            with self.assertRaises(Killed):
                sweep(translator=translator, models=["Product"])
        report = sweep(translator=translator, models=["Product"])
        self.assertEqual(calls["n"], 2)  # the third run does not pay for it again
        self.assertEqual(report.cooling_down, 1)

        Product.objects.filter(pk=product.pk).update(name="Pelmeni, renamed")
        translator._call = lambda items: FakeTranslator._call(translator, items)
        sweep(translator=translator, models=["Product"])
        product.refresh_from_db()
        self.assertEqual(product.name_ru, "Перевод: Pelmeni, renamed")

    def test_an_api_outage_does_not_count_towards_the_cooldown(self):
        (product,) = make_products(1)
        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        translator = FakeTranslator()
        outage = {"calls": 0}

        def unreachable(items):
            outage["calls"] += 1
            raise anthropic.APIConnectionError(request=request)

        translator._call = unreachable
        for _ in range(3):
            with self.assertRaises(anthropic.APIConnectionError):
                sweep(translator=translator, models=["Product"])
        self.assertEqual(outage["calls"], 3)  # retried every run, never cooled
        self.assertIsNone(cache.get(_inflight_key(f"api.Product:{product.pk}:name", product.name)))

        translator._call = lambda items: FakeTranslator._call(translator, items)
        sweep(translator=translator, models=["Product"])
        product.refresh_from_db()
        self.assertEqual(product.name_ru, "Перевод: Pelmeni 0")

    def test_a_timeout_counts_because_it_may_have_been_billed(self):
        (product,) = make_products(1)
        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        translator = FakeTranslator()

        def timed_out(items):
            raise anthropic.APITimeoutError(request=request)

        translator._call = timed_out
        with self.assertRaises(anthropic.APITimeoutError):
            sweep(translator=translator, models=["Product"])
        self.assertEqual(cache.get(_inflight_key(f"api.Product:{product.pk}:name", product.name)), 1)

    def test_translation_switched_off_counts_nothing(self):
        (product,) = make_products(1)
        for _ in range(3):
            with self.assertRaises(TranslationUnavailable):
                translate_instances([product], translator=Translator())  # no client, disabled
        self.assertIsNone(cache.get(_inflight_key(f"api.Product:{product.pk}:name", product.name)))

    def test_the_time_limit_is_not_mistaken_for_a_cache_error(self):
        (product,) = make_products(1)
        with patch("localization.services.cache") as slow:
            slow.get_many.side_effect = SoftTimeLimitExceeded()
            with self.assertRaises(SoftTimeLimitExceeded):
                translate_instances([product], translator=FakeTranslator())

    def test_translation_still_works_when_the_cache_is_down(self):
        (product,) = make_products(1)
        with patch("localization.services.cache") as broken:
            broken.get_many.side_effect = ConnectionError("redis down")
            broken.set_many.side_effect = ConnectionError("redis down")
            broken.delete_many.side_effect = ConnectionError("redis down")
            report = translate_instances([product], translator=FakeTranslator())
        product.refresh_from_db()
        self.assertEqual(report.translated, 2)
        self.assertTrue(product.name_ru)


@override_settings(CACHES=LOCMEM, TRANSLATION_ENABLED=True, TRANSLATION_SWEEP_BUDGET_SECONDS=123)
class SweepTaskTests(TestCase):
    def test_the_periodic_task_runs_the_sweep_with_its_budget(self):
        with patch("localization.tasks.sweep") as run:
            run.return_value.failed = []
            tasks.translate_stale_content_task.run()
        run.assert_called_once_with(time_budget=123)

    def test_the_task_limits_leave_room_for_the_batch_in_flight(self):
        task = tasks.translate_stale_content_task
        self.assertGreaterEqual(task.soft_time_limit, 123 + 300)
        self.assertGreater(task.time_limit, task.soft_time_limit)

    @override_settings(TRANSLATION_SWEEP_BUDGET_SECONDS=3600)
    def test_a_budget_longer_than_the_time_limit_is_capped(self):
        task = tasks.translate_stale_content_task
        self.assertLessEqual(tasks.sweep_budget() + tasks.SWEEP_ROOM_FOR_LAST_BATCH, task.soft_time_limit)
