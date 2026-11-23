from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.color import no_style
from django.db import connection
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from api.management.commands.reorganize_catalog import clean_product_name
from api.models import CategoryGroup, Order, OrderItem, Product, ProductCategory
from api.services.post_delivery_categories import all_products_have_post_delivery_category

User = get_user_model()

LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "product-storage-variant-tests",
    }
}


def make_product(name, storage=Product.Storage.READY, **kwargs):
    kwargs.setdefault("base_price", Decimal("10.00"))
    return Product.objects.create(name=name, storage=storage, **kwargs)


class DisplayNameAndValidationTests(TestCase):
    def setUp(self):
        self.frozen = make_product("Beef Cutlets", Product.Storage.FROZEN)
        self.ready = make_product("Beef Cutlets", variant_of=self.frozen)
        self.soup = make_product("Borscht")

    def test_display_name_marks_storage(self):
        self.assertEqual(self.frozen.display_name, "Beef Cutlets (Frozen)")
        self.assertEqual(self.ready.display_name, "Beef Cutlets (Ready to eat)")
        self.assertEqual(self.soup.display_name, "Borscht")

    def test_order_item_snapshot_uses_display_name(self):
        user = User.objects.create_user(name="B", email="b@storage.test", password="x")
        order = Order.objects.create(customer=user, status="paid")
        item = OrderItem.objects.create(order=order, product=self.ready, quantity=1)
        self.assertEqual(item.item_name, "Beef Cutlets (Ready to eat)")

    def test_family_cannot_have_two_versions_with_same_storage(self):
        duplicate = Product(name="Beef Cutlets", base_price=1, variant_of=self.frozen)
        duplicate.storage = Product.Storage.READY
        with self.assertRaises(ValidationError):
            duplicate.clean()

    def test_variant_of_must_point_at_main_product(self):
        nested = Product(name="x", base_price=1, storage="frozen", variant_of=self.ready)
        with self.assertRaises(ValidationError):
            nested.clean()

    def test_post_delivery_uses_ships_by_post(self):
        jerky = make_product("Jerky", ships_by_post=True)
        self.assertTrue(all_products_have_post_delivery_category([jerky]))
        self.assertFalse(all_products_have_post_delivery_category([jerky, self.soup]))


@override_settings(CACHES=LOCMEM)
class ProductListFilterTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.cutlets = ProductCategory.objects.create(name="Cutlets & Meatballs")
        self.frozen = make_product("Beef Cutlets", Product.Storage.FROZEN, sold_quantity=50)
        self.ready = make_product("Beef Cutlets", variant_of=self.frozen, base_price=Decimal("19"))
        self.dumplings = make_product("Pork Pelmeni", Product.Storage.FROZEN)
        self.jerky = make_product("Beef Jerky", ships_by_post=True)
        for p in (self.frozen, self.ready):
            p.categories.add(self.cutlets)

    def ids(self, query=""):
        response = self.client.get(f"/api/products/?limit=100&no_cache=1&{query}")
        self.assertEqual(response.status_code, 200)
        return {row["id"] for row in response.json()["results"]}

    def test_storage_filter(self):
        self.assertEqual(self.ids("storage=frozen"), {self.frozen.id, self.dumplings.id})
        self.assertEqual(self.ids("storage=ready"), {self.ready.id, self.jerky.id})

    def test_ships_by_post_filter(self):
        self.assertEqual(self.ids("ships_by_post=1"), {self.jerky.id})

    def test_storage_shortcut_group(self):
        tile = CategoryGroup.objects.create(name="Frozen", storage_filter="frozen")
        self.assertEqual(self.ids(f"category_group={tile.id}"), {self.frozen.id, self.dumplings.id})

    def test_collapse_variants_shows_one_card_per_family(self):
        ids = self.ids("collapse_variants=1")
        self.assertIn(self.frozen.id, ids)
        self.assertNotIn(self.ready.id, ids)
        # Without the flag every product is returned (carts, wishlists need them all).
        self.assertIn(self.ready.id, self.ids())

    def test_collapse_keeps_variant_when_main_is_filtered_out(self):
        self.assertEqual(self.ids("collapse_variants=1&storage=ready"), {self.ready.id, self.jerky.id})
        self.frozen.active = False
        self.frozen.save()
        self.assertIn(self.ready.id, self.ids("collapse_variants=1"))

    def test_collapse_with_category_filter(self):
        ids = self.ids(f"collapse_variants=1&categories={self.cutlets.id}&sort=category_asc")
        self.assertEqual(ids, {self.frozen.id})

    def test_collapse_excludes_whole_family_of_excluded_product(self):
        ids = self.ids(f"collapse_variants=1&exclude={self.ready.id}")
        self.assertNotIn(self.frozen.id, ids)
        self.assertNotIn(self.ready.id, ids)
        self.assertIn(self.frozen.id, self.ids(f"exclude={self.ready.id}"))

    def test_variants_payload_in_list_and_detail(self):
        response = self.client.get("/api/products/?limit=100&no_cache=1&collapse_variants=1")
        row = next(r for r in response.json()["results"] if r["id"] == self.frozen.id)
        self.assertEqual(row["storage"], "frozen")
        self.assertEqual(row["storage_label"], "Frozen")
        self.assertEqual(
            [(v["id"], v["storage"]) for v in row["variants"]],
            [(self.ready.id, "ready"), (self.frozen.id, "frozen")],
        )
        detail = self.client.get(f"/api/products/{self.ready.id}/").json()
        self.assertEqual(len(detail["variants"]), 2)
        self.assertEqual(detail["variant_of"], self.frozen.id)
        solo = self.client.get(f"/api/products/{self.jerky.id}/").json()
        self.assertEqual(solo["variants"], [])
        self.assertTrue(solo["ships_by_post"])

    def test_inactive_version_is_not_offered(self):
        self.ready.active = False
        self.ready.save()
        detail = self.client.get(f"/api/products/{self.frozen.id}/").json()
        self.assertEqual(detail["variants"], [])

    def test_merged_category_id_redirects_to_survivor(self):
        # 15 ("Prepared Cutlets & Meatballs") was merged into 23 by reorganize_catalog.
        survivor = ProductCategory.objects.create(pk=23, name="Cutlets & Meatballs 2")
        self.dumplings.categories.add(survivor)
        self.assertEqual(self.ids("categories=15"), {self.dumplings.id})

    def test_category_groups_report_storage_filter_and_count(self):
        CategoryGroup.objects.create(name="Frozen", storage_filter="frozen")
        groups = self.client.get("/api/category-groups/").json()
        tile = next(g for g in groups if g["name"] == "Frozen")
        self.assertEqual(tile["storage_filter"], "frozen")
        self.assertEqual(tile["products_count"], 2)


class CleanProductNameTests(TestCase):
    def test_prefixes(self):
        self.assertEqual(clean_product_name("Frozen Dumplings stuffed with Pork"), "Dumplings stuffed with Pork")
        self.assertEqual(clean_product_name("Chilled Prepared Meat Cutlets"), "Meat Cutlets")
        self.assertEqual(clean_product_name("Chilled prepared Chicken and Cheese Cutlets"), "Chicken and Cheese Cutlets")
        self.assertEqual(clean_product_name("Frozen lazy Chicken Kyiv Cutlets"), "Lazy Chicken Kyiv Cutlets")
        self.assertEqual(clean_product_name("Homemade  Pork Jerky Original"), "Homemade Pork Jerky Original")
        self.assertEqual(clean_product_name("Borscht"), "Borscht")


@override_settings(CACHES=LOCMEM, FROZEN_CATEGORY_GROUP_ID=2, POST_DELIVERY_CATEGORY_GROUP_ID=1)
class ReorganizeCatalogCommandTests(TestCase):
    """Runs the real plan against a tiny copy of the production rows it touches."""

    def setUp(self):
        cache.clear()
        cat = lambda pk, name: ProductCategory.objects.create(pk=pk, name=name)  # noqa: E731
        self.crepes = cat(8, "Frozen Stuffed Crepes")
        self.chilled_crepes = cat(30, "Chilled Stuffed Crepes")
        self.cutlets = cat(23, "Frozen Cutlets and Meatballs")
        self.prepared_cutlets = cat(15, "Prepared Cutlets & Meatballs")
        self.main = cat(25, "Main and Side Dishes")
        self.cheesecakes = cat(14, "Cheesecakes")
        self.sausages = cat(12, "Sausage and Pork Fat")
        self.pork_fat = cat(18, "Pork Fat")
        self.marinated = cat(2, "Marinated Meat Ready for Grill")

        self.post_group = CategoryGroup.objects.create(pk=1, name="Delivery by post")
        self.post_group.categories.add(self.marinated, self.pork_fat)
        self.frozen_group = CategoryGroup.objects.create(pk=2, name="Frozen products")
        self.frozen_group.categories.add(self.crepes, self.cutlets, self.cheesecakes)
        CategoryGroup.objects.create(pk=3, name="Prepared products").categories.add(
            self.main, self.prepared_cutlets
        )

        def prod(pk, name, storage, *cats, sold=0):
            p = Product.objects.create(
                pk=pk, name=name, storage=storage, base_price=Decimal("10"), sold_quantity=sold
            )
            p.categories.add(*cats)
            return p

        self.frozen_beef = prod(53, "Frozen Beef Cutlets", "frozen", self.cutlets, sold=10)
        self.chilled_beef = prod(160, "Chilled Prepared Beef Cutlets", "ready", self.main, self.prepared_cutlets, sold=40)
        self.frozen_crepe = prod(29, "Frozen Crepes stuffed with Apple and Cinnamon", "frozen", self.crepes)
        self.chilled_crepe = prod(278, "Chilled Stuffed Crepes with Apple and Cinnamon", "ready", self.chilled_crepes)
        self.chilled_cheesecake = prod(88, "Chilled Prepared Cheesecakes", "ready", self.cheesecakes)
        self.salo = prod(184, "Salted Pork Fat", "ready", self.pork_fat, self.sausages)

        # Rows above use explicit production ids; move the id sequences past them.
        with connection.cursor() as cursor:
            for sql in connection.ops.sequence_reset_sql(
                no_style(), [CategoryGroup, Product, ProductCategory]
            ):
                cursor.execute(sql)

    def run_command(self, *args):
        out = StringIO()
        call_command("reorganize_catalog", *args, stdout=out)
        return out.getvalue()

    def test_dry_run_changes_nothing(self):
        output = self.run_command()
        self.assertIn("Dry run", output)
        self.assertTrue(ProductCategory.objects.filter(pk=30).exists())
        self.frozen_beef.refresh_from_db()
        self.assertEqual(self.frozen_beef.name, "Frozen Beef Cutlets")
        self.assertIsNone(Product.objects.get(pk=160).variant_of_id)

    def test_apply_reorganises_and_is_idempotent(self):
        self.run_command("--apply")

        # Categories merged and renamed; old ids gone.
        self.assertFalse(ProductCategory.objects.filter(pk__in=[30, 15]).exists())
        self.assertEqual(ProductCategory.objects.get(pk=8).name, "Stuffed Crepes")
        self.assertEqual(ProductCategory.objects.get(pk=23).name, "Cutlets & Meatballs")
        self.assertEqual(ProductCategory.objects.get(pk=12).name, "Sausages")
        self.assertIn(self.crepes, Product.objects.get(pk=278).categories.all())

        # Pork fat keeps only its own category.
        self.assertEqual(list(Product.objects.get(pk=184).categories.values_list("pk", flat=True)), [18])

        # Families: best seller (chilled beef) is main; shared names; shared categories.
        beef_main = Product.objects.get(pk=160)
        beef_variant = Product.objects.get(pk=53)
        self.assertIsNone(beef_main.variant_of_id)
        self.assertEqual(beef_variant.variant_of_id, 160)
        self.assertEqual(beef_main.name, "Beef Cutlets")
        self.assertEqual(beef_variant.name, "Beef Cutlets")
        self.assertEqual(
            set(beef_main.categories.values_list("pk", flat=True)),
            set(beef_variant.categories.values_list("pk", flat=True)),
        )
        self.assertEqual(Product.objects.get(pk=29).name, "Crepes Stuffed with Apple and Cinnamon")

        # Names cleaned outside families too.
        self.assertEqual(Product.objects.get(pk=88).name, "Cheesecakes")

        # Groups: frozen tile, post group gone, navigation groups rebuilt.
        tile = CategoryGroup.objects.get(pk=2)
        self.assertEqual((tile.name, tile.storage_filter, tile.categories.count()), ("Frozen", "frozen", 0))
        self.assertFalse(CategoryGroup.objects.filter(pk=1).exists())
        ready_meals = CategoryGroup.objects.get(pk=3)
        self.assertEqual(ready_meals.name, "Ready Meals")
        self.assertEqual(set(ready_meals.categories.values_list("pk", flat=True)), {25, 23, 8})
        self.assertTrue(CategoryGroup.objects.filter(name="Bakery & Desserts").exists())

        second = self.run_command("--apply")
        self.assertIn("Applied 0 change(s)", second)
