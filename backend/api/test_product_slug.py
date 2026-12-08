from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from api.models import Product, ProductFamily


def make(name, **kw):
    return Product.objects.create(name=name, base_price=Decimal("5.00"), **kw)


class ProductSlugTests(TestCase):
    def test_slug_built_from_name_filling_size_and_frozen(self):
        fam = ProductFamily.objects.create(name="Pelmeni")
        a = make("Pelmeni", family=fam, filling="Beef", size="500 g")
        b = make("Pelmeni", family=fam, filling="Beef", size="500 g", storage="frozen")
        self.assertEqual(a.slug, "pelmeni-beef-500-g")
        self.assertEqual(b.slug, "pelmeni-beef-500-g-frozen")

    def test_collision_gets_suffix_and_digits_are_prefixed(self):
        self.assertEqual(make("Kutia").slug, "kutia")
        self.assertEqual(make("Kutia").slug, "kutia-2")
        self.assertEqual(make("500").slug, "product-500")

    def test_slug_follows_rename_and_old_address_still_resolves(self):
        p = make("Old name")
        p.name = "New name"
        p.save()
        p.refresh_from_db()
        self.assertEqual(p.slug, "new-name")
        p.name = "Third name"
        p.save()
        c = APIClient()
        for old in ("old-name", "new-name"):
            body = c.get(reverse("product-detail-by-slug", args=[old])).json()
            self.assertEqual(body["id"], p.id)
            self.assertEqual(body["slug"], "third-name")

    def test_renaming_back_drops_the_redirect(self):
        from api.models import ProductSlugHistory

        p = make("Alpha")
        p.name = "Beta"
        p.save()
        self.assertTrue(ProductSlugHistory.objects.filter(slug="alpha").exists())
        p.name = "Alpha"
        p.save()
        self.assertEqual(p.slug, "alpha")
        self.assertFalse(ProductSlugHistory.objects.filter(slug="alpha").exists())

    def test_slug_is_stable_when_nothing_changes(self):
        make("Kutia")
        b = make("Kutia")
        b.base_price = Decimal("9.00")
        b.save()
        b.refresh_from_db()
        self.assertEqual(b.slug, "kutia-2")

    def test_current_slug_wins_over_someone_elses_old_one(self):
        a = make("Alpha")
        a.name = "Beta"
        a.save()
        b = make("Alpha")  # takes over the address a used to have
        self.assertEqual(b.slug, "alpha")
        body = APIClient().get(reverse("product-detail-by-slug", args=["alpha"])).json()
        self.assertEqual(body["id"], b.id)

    def test_detail_by_slug_and_id(self):
        p = make("Syrniki")
        c = APIClient()
        by_slug = c.get(reverse("product-detail-by-slug", args=[p.slug]))
        by_id = c.get(reverse("product-detail", args=[p.id]))
        self.assertEqual(by_slug.status_code, 200)
        self.assertEqual(by_slug.json()["id"], p.id)
        self.assertEqual(by_slug.json()["slug"], "syrniki")
        self.assertEqual(by_id.json()["slug"], "syrniki")

    def test_unknown_or_inactive_slug_is_404(self):
        p = make("Hidden", active=False)
        c = APIClient()
        self.assertEqual(c.get("/api/products/nope/").status_code, 404)
        self.assertEqual(c.get(f"/api/products/{p.slug}/").status_code, 404)


class SlugRepeatedWordsTests(TestCase):
    """Words the name already says are not added again from filling / size."""

    def test_filling_already_in_name_is_not_repeated(self):
        fam = ProductFamily.objects.create(name="Pelmeni")
        a = make("Dumplings stuffed with Beef", family=fam, filling="Beef")
        b = make("Dumplings stuffed with Beef", family=fam, filling="Beef", storage="frozen")
        self.assertEqual(a.slug, "dumplings-stuffed-with-beef")
        self.assertEqual(b.slug, "dumplings-stuffed-with-beef-frozen")

    def test_multi_word_filling_with_different_joiner(self):
        fam = ProductFamily.objects.create(name="Varenyky")
        p = make("Varenyky stuffed with Potato and Fried Onion", family=fam,
                 filling="Potato & Fried Onion")
        self.assertEqual(p.slug, "varenyky-stuffed-with-potato-and-fried-onion")

    def test_only_the_missing_words_are_added(self):
        fam = ProductFamily.objects.create(name="Cheesecakes")
        p = make("Cheesecakes with Raisins", family=fam, filling="Vanilla with Raisins")
        self.assertEqual(p.slug, "cheesecakes-with-raisins-vanilla")

    def test_filling_missing_from_name_is_kept(self):
        fam = ProductFamily.objects.create(name="Meatballs")
        p = make("Meatballs and tomato sauce", family=fam, filling="Chicken")
        self.assertEqual(p.slug, "meatballs-and-tomato-sauce-chicken")

    def test_a_filling_word_is_not_matched_inside_another_word(self):
        fam = ProductFamily.objects.create(name="Meatballs")
        p = make("Meatballs in sauce", family=fam, filling="Meat")
        self.assertEqual(p.slug, "meatballs-in-sauce-meat")

    def test_size_already_in_name_is_not_repeated(self):
        fam = ProductFamily.objects.create(name="Biscuits")
        a = make("Nut-shaped biscuits 500g", family=fam, size="500 g")
        b = make("Mini Buns with Meat", family=fam, size="Mini")
        c = make("Nut-shaped biscuits", family=fam, size="1 kg")
        self.assertEqual(a.slug, "nut-shaped-biscuits-500g")
        self.assertEqual(b.slug, "mini-buns-with-meat")
        self.assertEqual(c.slug, "nut-shaped-biscuits-1-kg")

    def test_brackets_separate_words(self):
        fam = ProductFamily.objects.create(name="Varenyky")
        p = make("Varenyky stuffed with Potato(dumplings)", family=fam, filling="Potato",
                 storage="frozen")
        self.assertEqual(p.slug, "varenyky-stuffed-with-potato-dumplings-frozen")

    def test_joining_words_of_a_filling_are_not_added_alone(self):
        fam = ProductFamily.objects.create(name="Meatballs")
        p = make("Meatballs and tomato sauce", family=fam, filling="Meat in Tomato Sauce")
        self.assertEqual(p.slug, "meatballs-and-tomato-sauce-meat")


class RebuildSlugsMigrationTests(TestCase):
    """``0072_rebuild_product_slugs`` run on products that still have old-rule slugs."""

    def rebuild(self):
        import importlib

        from django.apps import apps

        migration = importlib.import_module("api.migrations.0072_rebuild_product_slugs")
        migration.rebuild_slugs(apps, None)

    def test_a_live_address_keeps_opening_the_same_product(self):
        from api.models import ProductSlugHistory

        # Old rule: a = "beef-dumplings-beef", b = "beef-dumplings". The new rule gives
        # a the base "beef-dumplings" too, but that link opens b today.
        a = make("Beef Dumplings", filling="Beef")
        b = make("Beef Dumplings")
        Product.objects.filter(pk=a.pk).update(slug="beef-dumplings-beef")
        Product.objects.filter(pk=b.pk).update(slug="beef-dumplings")

        self.rebuild()
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual(b.slug, "beef-dumplings")
        self.assertEqual(a.slug, "beef-dumplings-2")
        self.assertEqual(
            ProductSlugHistory.objects.get(slug="beef-dumplings-beef").product_id, a.pk
        )
        c = APIClient()
        for old, product in (("beef-dumplings", b), ("beef-dumplings-beef", a)):
            body = c.get(reverse("product-detail-by-slug", args=[old])).json()
            self.assertEqual(body["id"], product.id)

    def test_repeated_words_are_dropped_and_old_address_redirects(self):
        p = make("Cabbage Rolls stuffed with Chicken", filling="Chicken")
        Product.objects.filter(pk=p.pk).update(slug="cabbage-rolls-stuffed-with-chicken-chicken")
        self.rebuild()
        p.refresh_from_db()
        self.assertEqual(p.slug, "cabbage-rolls-stuffed-with-chicken")
        body = APIClient().get(
            reverse("product-detail-by-slug", args=["cabbage-rolls-stuffed-with-chicken-chicken"])
        ).json()
        self.assertEqual(body["id"], p.id)
