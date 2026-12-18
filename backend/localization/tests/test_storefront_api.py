from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from api.models import CategoryGroup, HolidayEvent, Product, ProductCategory, ProductFamily
from localization.content import explicit_language, storage_label
from localization.middleware import SiteLanguageMiddleware, is_customer_api_path

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "l10n-api"}}


def names(response):
    data = response.json()
    rows = data["results"] if isinstance(data, dict) and "results" in data else data
    return [row["name"] for row in rows]


@override_settings(CACHES=LOCMEM, TRANSLATION_ENABLED=False)
class CatalogueLanguageTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.shelf = ProductCategory.objects.create(
            name="Pelmeni", name_ru="Пельмени", name_uk="Пельмені"
        )
        self.beef = Product.objects.create(
            name="Beef pelmeni",
            name_ru="Пельмени с говядиной",
            name_uk="Пельмені з яловичиною",
            description="Juicy.",
            description_ru="Сочные.",
            base_price=Decimal("9.00"),
            storage=Product.Storage.FROZEN,
        )
        self.beef.categories.add(self.shelf)
        self.cake = Product.objects.create(name="Honey cake", base_price=Decimal("5.00"))
        self.cake.categories.add(self.shelf)

    def test_catalogue_follows_the_lang_parameter_and_falls_back_to_english(self):
        en = self.client.get("/api/products/", {"sort": "name_asc"})
        ru = self.client.get("/api/products/", {"sort": "name_asc", "lang": "ru"})
        self.assertEqual(names(en), ["Beef pelmeni", "Honey cake"])
        self.assertEqual(sorted(names(ru)), ["Honey cake", "Пельмени с говядиной"])
        row = next(r for r in ru.json()["results"] if r["id"] == self.beef.id)
        self.assertEqual(row["description"], "Сочные.")
        self.assertEqual(row["storage_label"], storage_label("frozen", "ru"))
        self.assertEqual(row["categories"], ["Пельмени"])
        self.assertEqual(ru["Content-Language"], "ru")
        self.assertIn("X-Site-Language", ru["Vary"])

    def test_the_header_works_too_and_ua_means_ukrainian(self):
        uk = self.client.get("/api/products/", HTTP_X_SITE_LANGUAGE="ua")
        self.assertIn("Пельмені з яловичиною", names(uk))

    def test_cached_pages_never_leak_between_languages(self):
        for _ in range(2):  # second round is served from the cache
            en = names(self.client.get("/api/products/"))
            ru = names(self.client.get("/api/products/", {"lang": "ru"}))
            uk = names(self.client.get("/api/products/", HTTP_X_SITE_LANGUAGE="uk"))
            self.assertIn("Beef pelmeni", en)
            self.assertIn("Пельмени с говядиной", ru)
            self.assertIn("Пельмені з яловичиною", uk)
        detail_en = self.client.get(f"/api/products/{self.beef.id}/").json()["name"]
        detail_ru = self.client.get(f"/api/products/{self.beef.id}/", {"lang": "ru"}).json()["name"]
        self.assertEqual((detail_en, detail_ru), ("Beef pelmeni", "Пельмени с говядиной"))

    def test_search_finds_russian_and_ukrainian_words_on_any_page(self):
        self.assertEqual(names(self.client.get("/api/products/", {"search": "говядин"})), ["Beef pelmeni"])
        self.assertEqual(
            names(self.client.get("/api/products/", {"search": "яловичин", "lang": "uk"})),
            ["Пельмені з яловичиною"],
        )

    def test_sorting_by_name_uses_the_translated_name(self):
        Product.objects.filter(pk=self.cake.pk).update(name_ru="Медовик")
        cache.clear()
        ru = names(self.client.get("/api/products/", {"sort": "name_asc", "lang": "ru"}))
        self.assertEqual(ru, ["Медовик", "Пельмени с говядиной"])

    def test_shelves_and_sections_keep_their_english_name_for_client_logic(self):
        group = CategoryGroup.objects.create(name="Frozen", name_ru="Заморозка")
        group.categories.add(self.shelf)
        shelves = self.client.get("/api/categories/", {"lang": "ru"}).json()
        shelf = next(s for s in shelves if s["id"] == self.shelf.id)
        self.assertEqual((shelf["name"], shelf["name_en"]), ("Пельмени", "Pelmeni"))
        groups = self.client.get("/api/category-groups/", {"lang": "ru"}).json()
        row = next(g for g in groups if g["id"] == group.id)
        self.assertEqual((row["name"], row["name_en"]), ("Заморозка", "Frozen"))
        self.assertEqual(row["category_names"], ["Пельмени"])

    def test_card_options_are_translated(self):
        family = ProductFamily.objects.create(
            name="Pelmeni", name_ru="Пельмени", filling_label="Filling", filling_label_ru="Начинка"
        )
        Product.objects.filter(pk=self.beef.pk).update(family=family, filling="Beef", filling_ru="Говядина")
        Product.objects.filter(pk=self.cake.pk).update(family=family, filling="Pork")
        cache.clear()
        row = self.client.get(f"/api/products/{self.beef.id}/", {"lang": "ru"}).json()
        self.assertEqual(row["family"]["filling_label"], "Начинка")
        fillings = {option["id"]: option["filling"] for option in row["options"]}
        self.assertEqual(fillings, {self.beef.id: "Говядина", self.cake.id: "Pork"})

    def test_holiday_events_are_translated(self):
        HolidayEvent.objects.create(
            name="Christmas",
            name_ru="Рождество",
            theme=HolidayEvent.Theme.CHRISTMAS,
            delivery_window_label="Delivered 22-24 December",
            delivery_window_label_ru="Доставка 22–24 декабря",
            active=True,
        )
        row = self.client.get("/api/holiday-events/", {"lang": "ru"}).json()[0]
        self.assertEqual(row["name"], "Рождество")
        self.assertEqual(row["label"], "🎄 Рождество")
        self.assertEqual(row["delivery_window_label"], "Доставка 22–24 декабря")
        en = self.client.get("/api/holiday-events/").json()[0]
        self.assertEqual(en["name"], "Christmas")


@override_settings(CACHES=LOCMEM)
class RememberLanguageTests(TestCase):
    def test_a_signed_in_customer_keeps_the_language_they_use(self):
        user = get_user_model().objects.create_user(
            email="ana@example.com", password="Sup3rSecret!", first_name="Ana", surname="Lee"
        )
        client = APIClient()
        client.force_authenticate(user)
        client.get("/api/cart/", HTTP_X_SITE_LANGUAGE="uk")
        user.refresh_from_db()
        self.assertEqual(user.preferred_language, "uk")

    def test_requests_without_a_language_change_nothing(self):
        user = get_user_model().objects.create_user(
            email="bo@example.com", password="Sup3rSecret!", first_name="Bo", surname="Lee"
        )
        user.preferred_language = "ru"
        user.save()
        client = APIClient()
        client.force_authenticate(user)
        client.get("/api/cart/")
        user.refresh_from_db()
        self.assertEqual(user.preferred_language, "ru")


class MiddlewareScopeTests(SimpleTestCase):
    def test_only_customer_api_paths_are_switched(self):
        self.assertTrue(is_customer_api_path("/api/products/"))
        self.assertTrue(is_customer_api_path("/api/auth/login/"))
        for path in ("/api/admin/orders/", "/api/festival/menu/", "/admin/", "/api/payments/webhook/"):
            self.assertFalse(is_customer_api_path(path), path)

    def test_explicit_language_is_only_set_while_the_request_runs(self):
        seen = {}

        def view(request):
            from django.http import HttpResponse
            from django.utils import translation

            seen["explicit"] = explicit_language()
            seen["active"] = translation.get_language()
            return HttpResponse("ok")

        middleware = SiteLanguageMiddleware(view)
        middleware(RequestFactory().get("/api/products/", HTTP_X_SITE_LANGUAGE="ru"))
        self.assertEqual(seen, {"explicit": "ru", "active": "ru"})
        self.assertIsNone(explicit_language())

        middleware(RequestFactory().get("/api/admin/orders/", HTTP_X_SITE_LANGUAGE="ru"))
        self.assertIsNone(seen["explicit"])  # staff API: the header is ignored
        self.assertNotEqual(seen["active"], "ru")
