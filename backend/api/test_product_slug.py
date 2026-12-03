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
