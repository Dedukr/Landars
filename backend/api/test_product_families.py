from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.color import no_style
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from api import catalog_families as families_plan
from api.forms import CategoryGroupAdminForm
from api.management.commands.reorganize_catalog import clean_product_name
from api.models import (
    CategoryGroup,
    Order,
    OrderItem,
    Product,
    ProductCategory,
    ProductFamily,
    ProductImage,
    ProductReview,
)
from api.services.post_delivery_categories import all_products_have_post_delivery_category
from api.services.product_families import (
    build_options_map,
    family_ids_for,
    rebuild_family_sales_counters,
)
from api.services.promotions import compute_promo, product_has_jerky_promo

User = get_user_model()

LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "product-family-tests",
    }
}


def make_product(name, storage=Product.Storage.READY, **kwargs):
    kwargs.setdefault("base_price", Decimal("10.00"))
    return Product.objects.create(name=name, storage=storage, **kwargs)


def make_family(name, *products, categories=(), promo_group=""):
    family = ProductFamily.objects.create(name=name, promo_group=promo_group)
    if categories:
        family.categories.set(categories)
    for product, filling, size in products:
        product.family = family
        product.filling = filling
        product.size = size
        product.save()
    return family


class ModelRulesTests(TestCase):
    def setUp(self):
        self.pelmeni_beef = make_product("Dumplings stuffed with Beef", Product.Storage.FROZEN)
        self.pelmeni_lamb = make_product("Dumplings stuffed with Lamb", Product.Storage.FROZEN)
        self.cutlet_f = make_product("Beef Cutlets", Product.Storage.FROZEN)
        self.cutlet_r = make_product("Beef Cutlets")
        self.pelmeni = make_family(
            "Pelmeni", (self.pelmeni_beef, "Beef", ""), (self.pelmeni_lamb, "Lamb", "")
        )
        self.cutlets = make_family("Cutlets", (self.cutlet_f, "Beef", ""), (self.cutlet_r, "Beef", ""))

    def test_display_name_marks_storage(self):
        self.assertEqual(self.cutlet_f.display_name, "Beef Cutlets (Frozen)")
        self.assertEqual(self.cutlet_r.display_name, "Beef Cutlets (Fresh)")
        self.assertEqual(self.pelmeni_lamb.display_name, "Dumplings stuffed with Lamb (Frozen)")
        self.assertEqual(make_product("Borscht").display_name, "Borscht")

    def test_ready_only_filling_has_plain_name(self):
        ready_only = make_product("Chicken & Cheese Cutlets")
        make_family("x", (ready_only, "Chicken & Cheese", ""))
        self.assertEqual(ready_only.display_name, "Chicken & Cheese Cutlets")

    def test_str_tells_versions_apart(self):
        self.assertNotEqual(str(self.cutlet_f), str(self.cutlet_r))
        self.assertIn("Frozen", str(self.cutlet_f))

    def test_order_item_snapshot_uses_display_name(self):
        user = User.objects.create_user(name="B", email="b@fam.test", password="x")
        order = Order.objects.create(customer=user, status="paid")
        item = OrderItem.objects.create(order=order, product=self.cutlet_r, quantity=1)
        self.assertEqual(item.item_name, "Beef Cutlets (Fresh)")

    def test_clean_rejects_duplicate_option(self):
        dup = Product(
            name="again", base_price=1, family=self.pelmeni, filling="Beef", storage="frozen"
        )
        with self.assertRaises(ValidationError):
            dup.clean()

    def test_db_constraint_rejects_duplicate_option(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_product("again", Product.Storage.FROZEN, family=self.pelmeni, filling="Beef")

    def test_same_filling_other_storage_or_size_is_allowed(self):
        make_product("Beef dumplings ready", family=self.pelmeni, filling="Beef")
        make_product("Beef dumplings mini", Product.Storage.FROZEN, family=self.pelmeni, filling="Beef", size="Mini")

    def test_post_delivery_uses_ships_by_post(self):
        jerky = make_product("Jerky", ships_by_post=True)
        self.assertTrue(all_products_have_post_delivery_category([jerky]))
        self.assertFalse(all_products_have_post_delivery_category([jerky, make_product("Soup")]))

    def test_family_ids_cover_inactive_siblings(self):
        self.pelmeni_lamb.active = False
        self.pelmeni_lamb.save()
        self.assertEqual(
            family_ids_for([self.pelmeni_beef.id]),
            {self.pelmeni_beef.id, self.pelmeni_lamb.id},
        )


class CategorySyncTests(TestCase):
    def setUp(self):
        self.a = ProductCategory.objects.create(name="Cutlets")
        self.b = ProductCategory.objects.create(name="Main")
        self.c = ProductCategory.objects.create(name="Other")

    def cats(self, product):
        product.refresh_from_db()
        return set(product.categories.values_list("id", flat=True))

    def test_family_categories_are_copied_to_every_product(self):
        p1, p2 = make_product("a"), make_product("b")
        family = make_family("F", (p1, "a", ""), (p2, "b", ""), categories=[self.a, self.b])
        self.assertEqual(self.cats(p1), {self.a.id, self.b.id})
        self.assertEqual(self.cats(p2), {self.a.id, self.b.id})
        family.categories.set([self.a])
        self.assertEqual(self.cats(p1), {self.a.id})
        self.assertEqual(self.cats(p2), {self.a.id})

    def test_new_product_in_family_adopts_categories(self):
        family = make_family("F", categories=[self.a, self.b])
        product = make_product("new", family=family, filling="x")
        self.assertEqual(self.cats(product), {self.a.id, self.b.id})

    def test_manual_category_edit_is_reset_to_family(self):
        p1, p2 = make_product("a"), make_product("b")
        make_family("F", (p1, "a", ""), (p2, "b", ""), categories=[self.a])
        p1.categories.add(self.c)
        self.assertEqual(self.cats(p1), {self.a.id})

    def test_family_without_categories_adopts_union_and_keeps_products(self):
        p1, p2 = make_product("a"), make_product("b")
        p1.categories.add(self.a)
        p2.categories.add(self.b)
        family = make_family("F", (p1, "a", ""), (p2, "b", ""))
        from api.services.product_families import sync_family_categories

        self.assertEqual(sync_family_categories(family), 0)  # no categories: leaves products alone
        self.assertEqual(self.cats(p1), {self.a.id})
        sync_family_categories(family, adopt=True)
        self.assertEqual(self.cats(p1), {self.a.id, self.b.id})
        self.assertEqual(set(family.categories.values_list("id", flat=True)), {self.a.id, self.b.id})

    def test_standalone_products_keep_their_own_categories(self):
        solo = make_product("solo")
        solo.categories.add(self.c)
        self.assertEqual(self.cats(solo), {self.c.id})


@override_settings(CACHES=LOCMEM)
class ProductListTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.cat = ProductCategory.objects.create(name="Dumplings")
        self.other_cat = ProductCategory.objects.create(name="Soups")
        self.beef = make_product("Dumplings stuffed with Beef", "frozen", base_price=Decimal("12"), sold_quantity=5)
        self.lamb = make_product("Dumplings stuffed with Lamb", "frozen", base_price=Decimal("13"), sold_quantity=50)
        self.pork = make_product("Dumplings stuffed with Pork", "frozen", base_price=Decimal("11"), sold_quantity=1)
        self.pork_ready = make_product("Dumplings with Pork ready", base_price=Decimal("15"))
        self.family = make_family(
            "Pelmeni",
            (self.beef, "Beef", ""),
            (self.lamb, "Lamb", ""),
            (self.pork, "Pork", ""),
            (self.pork_ready, "Pork", ""),
            categories=[self.cat],
        )
        self.soup = make_product("Borscht", sold_quantity=20)
        self.soup.categories.add(self.other_cat)
        self.jerky = make_product("Beef Jerky", ships_by_post=True, sold_quantity=9)
        self.single = make_family("Solo card", (make_product("Only one"), "x", ""))

    def rows(self, query=""):
        response = self.client.get(f"/api/products/?limit=100&no_cache=1&{query}")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def ids(self, query=""):
        return {row["id"] for row in self.rows(query)["results"]}

    def test_without_collapse_every_sku_is_returned(self):
        ids = self.ids()
        for product in (self.beef, self.lamb, self.pork, self.pork_ready, self.soup):
            self.assertIn(product.id, ids)

    def test_one_card_per_family_and_storage_best_seller_first(self):
        data = self.rows("collapse_variants=1")
        ids = {r["id"] for r in data["results"]}
        self.assertIn(self.lamb.id, ids)  # best seller represents the frozen range
        self.assertIn(self.pork_ready.id, ids)  # the ready range is a card of its own
        for hidden in (self.beef, self.pork):
            self.assertNotIn(hidden.id, ids)
        self.assertEqual(data["count"], len(data["results"]))

    def test_options_payload(self):
        data = self.rows("collapse_variants=1")
        row = next(r for r in data["results"] if r["id"] == self.lamb.id)
        self.assertEqual(row["family"]["name"], "Pelmeni")
        self.assertEqual(row["family"]["filling_label"], "Filling")
        self.assertEqual(row["filling"], "Lamb")
        by_id = {o["id"]: o for o in row["options"]}
        # The frozen card offers only frozen versions: ready is its own card.
        self.assertEqual(set(by_id), {self.beef.id, self.lamb.id, self.pork.id})
        self.assertEqual({o["storage"] for o in row["options"]}, {"frozen"})
        self.assertEqual(by_id[self.pork.id]["price"], "11.00")
        self.assertEqual([o["filling"] for o in row["options"]], ["Beef", "Lamb", "Pork"])

    def test_a_storage_range_with_one_version_is_a_plain_card(self):
        row = next(
            r for r in self.rows("collapse_variants=1")["results"] if r["id"] == self.pork_ready.id
        )
        self.assertIsNone(row["family"])
        self.assertEqual(row["options"], [])
        # The product page still offers every version, frozen ones included.
        detail = self.client.get(f"/api/products/{self.pork_ready.id}/").json()
        self.assertEqual(
            {o["id"] for o in detail["options"]},
            {self.beef.id, self.lamb.id, self.pork.id, self.pork_ready.id},
        )

    def test_uncollapsed_lists_keep_every_version_as_an_option(self):
        row = next(r for r in self.rows()["results"] if r["id"] == self.lamb.id)
        self.assertIn(self.pork_ready.id, {o["id"] for o in row["options"]})

    def test_single_or_standalone_has_no_options(self):
        data = self.rows("collapse_variants=1")
        solo = next(r for r in data["results"] if r["name"] == "Only one")
        self.assertIsNone(solo["family"])
        self.assertEqual(solo["options"], [])
        borscht = next(r for r in data["results"] if r["id"] == self.soup.id)
        self.assertEqual(borscht["options"], [])

    def test_inactive_options_are_not_offered(self):
        self.beef.active = False
        self.beef.save()
        row = next(r for r in self.rows("collapse_variants=1")["results"] if r["id"] == self.lamb.id)
        self.assertNotIn(self.beef.id, {o["id"] for o in row["options"]})

    def test_family_with_one_active_product_acts_like_a_product(self):
        for product in (self.beef, self.pork, self.pork_ready):
            product.active = False
            product.save()
        row = next(r for r in self.rows("collapse_variants=1")["results"] if r["id"] == self.lamb.id)
        self.assertIsNone(row["family"])
        self.assertEqual(row["options"], [])

    def test_storage_filter_picks_matching_representative(self):
        ids = self.ids("collapse_variants=1&storage=ready")
        self.assertIn(self.pork_ready.id, ids)
        self.assertNotIn(self.lamb.id, ids)

    def test_search_picks_the_matching_filling(self):
        self.assertIn(self.beef.id, self.ids("collapse_variants=1&search=beef"))
        self.assertNotIn(self.lamb.id, self.ids("collapse_variants=1&search=beef"))
        ids = self.ids("collapse_variants=1&search=pork ready")
        self.assertEqual(ids & {self.pork_ready.id, self.pork.id, self.lamb.id}, {self.pork_ready.id})
        ids = self.ids("collapse_variants=1&search=pork fresh")  # the label works too
        self.assertEqual(ids & {self.pork_ready.id, self.pork.id, self.lamb.id}, {self.pork_ready.id})

    def test_price_filter_picks_a_sku_inside_the_range(self):
        ids = self.ids("collapse_variants=1&price_max=11.5")
        self.assertIn(self.pork.id, ids)
        self.assertNotIn(self.lamb.id, ids)
        self.assertEqual(self.ids("collapse_variants=1&price_min=14"), {self.pork_ready.id})

    def test_category_filter(self):
        ids = self.ids(f"collapse_variants=1&categories={self.cat.id}")
        self.assertEqual(ids, {self.lamb.id, self.pork_ready.id})

    def test_exclude_removes_the_whole_family(self):
        ids = self.ids(f"collapse_variants=1&exclude={self.beef.id}")
        for product in (self.beef, self.lamb, self.pork, self.pork_ready):
            self.assertNotIn(product.id, ids)
        self.assertIn(self.lamb.id, self.ids(f"exclude={self.beef.id}"))

    def test_pagination_counts_cards(self):
        data = self.rows("collapse_variants=1&limit=2&offset=0")
        total_cards = data["count"]
        self.assertEqual(len(data["results"]), 2)
        self.assertEqual(total_cards, 5)  # Pelmeni frozen + ready, Borscht, Jerky, "Only one"
        second = self.rows("collapse_variants=1&limit=2&offset=2")
        self.assertEqual(len({r["id"] for r in data["results"]} & {r["id"] for r in second["results"]}), 0)

    def test_sales_sort_uses_family_total(self):
        rebuild_family_sales_counters([self.family.id])
        ProductFamily.objects.filter(pk=self.family.pk).update(sold_quantity=500)
        results = self.rows("collapse_variants=1&sort=sales_desc")["results"]
        self.assertEqual(results[0]["id"], self.lamb.id)
        ProductFamily.objects.filter(pk=self.family.pk).update(sold_quantity=0)
        results = self.rows("collapse_variants=1&sort=sales_desc")["results"]
        self.assertNotEqual(results[0]["id"], self.lamb.id)

    def test_default_product_is_preferred(self):
        self.family.default_product = self.beef
        self.family.save()
        self.assertIn(self.beef.id, self.ids("collapse_variants=1"))

    def test_detail_has_family_and_options(self):
        detail = self.client.get(f"/api/products/{self.beef.id}/").json()
        self.assertEqual(detail["family"]["name"], "Pelmeni")
        self.assertEqual(len(detail["options"]), 4)
        self.assertEqual(detail["filling"], "Beef")
        solo = self.client.get(f"/api/products/{self.jerky.id}/").json()
        self.assertEqual(solo["options"], [])
        self.assertTrue(solo["ships_by_post"])

    def test_inactive_detail_is_404(self):
        self.pork_ready.active = False
        self.pork_ready.save()
        self.assertEqual(self.client.get(f"/api/products/{self.pork_ready.id}/").status_code, 404)

    def test_storage_group_tile_and_counts_are_cards(self):
        tile = CategoryGroup.objects.create(name="Frozen", storage_filter="frozen")
        groups = self.client.get("/api/category-groups/").json()
        row = next(g for g in groups if g["name"] == "Frozen")
        self.assertEqual(row["storage_filter"], "frozen")
        self.assertEqual(row["products_count"], 3)  # each frozen filling is a shop card
        self.assertEqual(self.ids(f"category_group={tile.id}"), {self.beef.id, self.lamb.id, self.pork.id})

    def test_post_group_tile_counts_cards_and_borrows_a_photo(self):
        # The migration seeds one tile; tests start from a clean slate.
        CategoryGroup.objects.filter(ships_by_post=True).delete()
        tile = CategoryGroup.objects.create(name="Delivery by post", ships_by_post=True)
        ProductImage.objects.create(product=self.jerky, image_url="https://cdn.test/jerky.jpg")
        row = next(
            g for g in self.client.get("/api/category-groups/").json() if g["id"] == tile.id
        )
        self.assertTrue(row["ships_by_post"])
        self.assertEqual(row["storage_filter"], "")
        self.assertEqual(row["category_ids"], [])
        self.assertEqual(row["products_count"], 1)  # the jerky is the only post card
        self.assertEqual(row["image_url"], "https://cdn.test/jerky.jpg")
        # A photo uploaded for the group itself wins over the borrowed one.
        tile.image_url = "https://cdn.test/post-tile.jpg"
        tile.save()
        cache.clear()
        row = next(
            g for g in self.client.get("/api/category-groups/").json() if g["id"] == tile.id
        )
        self.assertEqual(row["image_url"], "https://cdn.test/post-tile.jpg")

    def test_post_tile_is_not_a_storage_tile(self):
        form = CategoryGroupAdminForm(
            data={"name": "Both", "storage_filter": "frozen", "ships_by_post": "on"}
        )
        self.assertFalse(form.is_valid())
        self.assertIn("not both", str(form.errors))

    def test_category_product_count_is_per_card(self):
        categories = self.client.get("/api/categories/").json()
        pelmeni = next(c for c in categories if c["name"] == "Dumplings")
        self.assertEqual(pelmeni["products_count"], 4)  # every version is a shop card

    def test_options_map_uses_constant_queries(self):
        products = list(Product.objects.filter(family=self.family))
        # members, their images, the family row
        with self.assertNumQueries(3):
            build_options_map(products)

    def test_merged_category_id_redirects_to_survivor(self):
        survivor = ProductCategory.objects.create(pk=25, name="Main Dishes")
        self.soup.categories.add(survivor)
        self.assertEqual(self.ids("categories=15"), {self.soup.id})
        self.assertEqual(self.ids("categories=9"), {self.soup.id})


@override_settings(CACHES=LOCMEM)
class ReviewTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.beef = make_product("Beef dumplings", "frozen")
        self.lamb = make_product("Lamb dumplings", "frozen")
        self.family = make_family("Pelmeni", (self.beef, "Beef", ""), (self.lamb, "Lamb", ""))
        self.alone = make_product("Borscht")
        self.alice = User.objects.create_user(name="Alice", email="a@rev.test", password="x")
        self.bob = User.objects.create_user(name="Bob", email="b@rev.test", password="x")
        ProductReview.objects.create(product=self.beef, user=self.alice, rating=5, comment="great")
        ProductReview.objects.create(product=self.lamb, user=self.bob, rating=4, comment="good")
        ProductReview.objects.create(product=self.alone, user=self.bob, rating=3, comment="ok")

    def test_every_version_shows_all_reviews_of_the_card(self):
        for product in (self.beef, self.lamb):
            rows = self.client.get(f"/api/products/{product.id}/reviews/").json()
            self.assertEqual({r["comment"] for r in rows}, {"great", "good"})
        rows = self.client.get(f"/api/products/{self.alone.id}/reviews/").json()
        self.assertEqual([r["comment"] for r in rows], ["ok"])

    def test_reviews_say_which_version_was_reviewed(self):
        rows = self.client.get(f"/api/products/{self.beef.id}/reviews/").json()
        labels = {r["comment"]: r["option_label"] for r in rows}
        self.assertEqual(labels, {"great": "Beef · Frozen", "good": "Lamb · Frozen"})
        alone = self.client.get(f"/api/products/{self.alone.id}/reviews/").json()
        self.assertEqual(alone[0]["option_label"], "")

    def test_verified_purchase_counts_any_version_on_the_card(self):
        order = Order.objects.create(customer=self.alice, status="paid")
        OrderItem.objects.create(order=order, product=self.lamb, quantity=1)
        rows = self.client.get(f"/api/products/{self.beef.id}/reviews/").json()
        alice_review = next(r for r in rows if r["comment"] == "great")
        bob_review = next(r for r in rows if r["comment"] == "good")
        self.assertTrue(alice_review["is_verified_purchase"])
        self.assertFalse(bob_review["is_verified_purchase"])


class PromoAndSalesTests(TestCase):
    def setUp(self):
        self.family = make_family("Homemade Jerky", promo_group="jerky_5_1")
        self.skus = []
        for name, price in (("Beef", "6.00"), ("Chicken", "6.00"), ("Pork", "5.00")):
            p = make_product(f"{name} jerky", base_price=Decimal(price), family=self.family, filling=name)
            self.skus.append(p)

    def test_promo_pools_every_filling_and_gives_cheapest_free(self):
        class Line:
            def __init__(self, product, quantity):
                self.product, self.quantity, self.item_price = product, quantity, None

        beef, chicken, pork = self.skus
        result = compute_promo([Line(beef, 2), Line(chicken, 2), Line(pork, 2)])
        self.assertEqual(result.free_units, 1)
        self.assertEqual(result.discount, Decimal("5.00"))
        self.assertEqual(result.per_product_free, {pork.id: Decimal("1.00")})

    def test_family_sales_are_summed_and_orders_counted_once(self):
        user = User.objects.create_user(name="C", email="c@sales.test", password="x")
        order = Order.objects.create(customer=user, status="paid")
        OrderItem.objects.create(order=order, product=self.skus[0], quantity=2)
        OrderItem.objects.create(order=order, product=self.skus[1], quantity=3)
        rebuild_family_sales_counters([self.family.id])
        self.family.refresh_from_db()
        self.assertEqual((self.family.sold_quantity, self.family.sold_orders_count), (5, 1))


class CleanNameTests(TestCase):
    def test_prefixes(self):
        self.assertEqual(clean_product_name("Frozen Dumplings stuffed with Pork"), "Dumplings stuffed with Pork")
        self.assertEqual(clean_product_name("Chilled Prepared Meat Cutlets"), "Meat Cutlets")
        self.assertEqual(clean_product_name("Homemade  Pork Jerky Original"), "Homemade Pork Jerky Original")


@override_settings(CACHES=LOCMEM)
class ReorganizeCatalogCommandTests(TestCase):
    """Runs the command against a small copy of the production rows it touches."""

    def setUp(self):
        cache.clear()
        cat = lambda pk, name: ProductCategory.objects.create(pk=pk, name=name)  # noqa: E731
        # Mirror production ids: drop the "Delivery by post" tile migration 0066 seeds.
        CategoryGroup.objects.all().delete()
        self.cutlets = cat(23, "Frozen Cutlets and Meatballs")
        self.prepared = cat(15, "Prepared Cutlets & Meatballs")
        self.main = cat(25, "Main and Side Dishes")
        self.pork_fat = cat(18, "Pork Fat")
        self.sausages = cat(12, "Sausage and Pork Fat")
        CategoryGroup.objects.create(pk=1, name="Delivery by post")
        CategoryGroup.objects.create(pk=2, name="Frozen products")
        self.f_beef = Product.objects.create(
            pk=53, name="Frozen Beef Cutlets", storage="frozen", base_price=10, sold_quantity=5
        )
        self.r_beef = Product.objects.create(
            pk=160, name="Chilled Prepared Beef Cutlets", storage="ready", base_price=12, sold_quantity=40
        )
        self.f_fish = Product.objects.create(pk=52, name="Frozen Fish Cutlets", storage="frozen", base_price=9)
        self.heavy = Product.objects.create(pk=95, name="Buns", base_price=5, weight=Decimal("500.00"))
        self.f_beef.categories.add(self.cutlets)
        self.r_beef.categories.add(self.main, self.prepared)
        self.f_fish.categories.add(self.cutlets)
        self.heavy.categories.add(self.main)
        with connection.cursor() as cursor:
            for sql in connection.ops.sequence_reset_sql(
                no_style(), [CategoryGroup, Product, ProductCategory]
            ):
                cursor.execute(sql)
        self.spec = families_plan.FamilySpec(
            key="CUT",
            name="Cutlets",
            filling_label="Meat",
            skus=((53, "Beef", ""), (160, "Beef", ""), (52, "Fish", "")),
            shelf="main",
        )

    def run_command(self, *args):
        out = StringIO()
        with patch.object(families_plan, "FAMILIES", [self.spec]):
            call_command("reorganize_catalog", *args, stdout=out)
        return out.getvalue()

    def test_dry_run_changes_nothing(self):
        self.assertIn("Dry run", self.run_command())
        self.assertFalse(ProductFamily.objects.exists())
        self.assertEqual(Product.objects.get(pk=53).name, "Frozen Beef Cutlets")

    def test_apply_builds_card_and_is_idempotent(self):
        self.run_command("--apply")
        family = ProductFamily.objects.get(name="Cutlets")
        self.assertEqual(family.filling_label, "Meat")
        beef_f, beef_r, fish = (Product.objects.get(pk=i) for i in (53, 160, 52))
        for product in (beef_f, beef_r, fish):
            self.assertEqual(product.family_id, family.id)
        self.assertEqual((beef_f.filling, beef_r.filling, fish.filling), ("Beef", "Beef", "Fish"))
        # Twins share one name (best seller's), no Frozen/Chilled words.
        self.assertEqual(beef_f.name, "Beef Cutlets")
        self.assertEqual(beef_r.name, "Beef Cutlets")
        self.assertEqual(fish.name, "Fish Cutlets")
        for product in (beef_f, beef_r, fish):
            self.assertEqual(set(product.categories.values_list("id", flat=True)), {25})
        # One shelf per card; merged categories are gone, weight fixed.
        self.assertEqual(ProductCategory.objects.get(pk=25).name, "Main Dishes")
        for old in (15, 23, 12, 18):
            self.assertEqual(ProductCategory.objects.filter(pk=old).exists(), old == 12)
        self.assertEqual(ProductCategory.objects.get(pk=12).name, "Sausages, Salo & Jerky")
        self.assertEqual(Product.objects.get(pk=95).weight, Decimal("0.50"))
        # Frozen tile / post group.
        tile = CategoryGroup.objects.get(pk=2)
        self.assertEqual((tile.name, tile.storage_filter), ("Frozen", "frozen"))
        self.assertFalse(CategoryGroup.objects.filter(pk=1).exists())
        self.assertIn("Applied 0 change(s)", self.run_command("--apply"))

    def test_undo_families_detaches_everything(self):
        self.run_command("--apply")
        self.run_command("--undo-families", "--apply")
        self.assertFalse(ProductFamily.objects.exists())
        product = Product.objects.get(pk=53)
        self.assertIsNone(product.family_id)
        self.assertEqual((product.filling, product.size), ("", ""))
        self.assertEqual(product.name, "Beef Cutlets")  # names and history untouched


class IntegrityCommandTests(TestCase):
    def run_check(self, *args):
        out = StringIO()
        try:
            call_command("check_catalog_integrity", *args, stdout=out)
            return 0, out.getvalue()
        except SystemExit as exc:
            return exc.code, out.getvalue()

    def test_clean_catalogue_passes(self):
        cat = ProductCategory.objects.create(name="Cutlets")
        CategoryGroup.objects.create(name="Ready").categories.add(cat)
        a, b = make_product("a", "frozen"), make_product("b")
        make_family("Cutlets", (a, "Beef", ""), (b, "Beef", ""), categories=[cat])
        code, output = self.run_check()
        self.assertEqual(code, 0, output)

    def test_category_drift_is_an_error(self):
        cat = ProductCategory.objects.create(name="Cutlets")
        a, b = make_product("a", "frozen"), make_product("b")
        make_family("Cutlets", (a, "Beef", ""), (b, "Beef", ""), categories=[cat])
        # Bypass the signals the way a raw SQL / bulk edit would.
        Product.categories.through.objects.filter(product=a).delete()
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("C1", output)

    def test_bad_weight_and_single_card_are_reported(self):
        make_product("Heavy", weight=Decimal("500"))
        lone = make_product("Lone")
        make_family("Lonely", (lone, "x", ""))
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("C8", output)
        self.assertIn("C3", output)

    def test_family_sales_mismatch(self):
        a, b = make_product("a"), make_product("b")
        family = make_family("F", (a, "a", ""), (b, "b", ""))
        ProductFamily.objects.filter(pk=family.pk).update(sold_quantity=99)
        code, output = self.run_check()
        self.assertIn("C10", output)

    def test_strict_turns_warnings_into_failures(self):
        shelf = ProductCategory.objects.create(name="Shelf")
        CategoryGroup.objects.create(name="Section").categories.add(shelf)
        lone = make_product("Lone")
        make_family("Lonely", (lone, "x", ""), categories=[shelf])
        self.assertEqual(self.run_check()[0], 0)
        self.assertEqual(self.run_check("--strict")[0], 1)


class PromoGroupSyncTests(TestCase):
    """Jerky 5+1 lives on the card; every product on it follows."""

    def test_card_promo_is_copied_to_every_product(self):
        p1, p2 = make_product("a"), make_product("b")
        family = make_family("F", (p1, "a", ""), (p2, "b", ""))
        family.promo_group = "jerky_5_1"
        family.save()
        for product in (p1, p2):
            product.refresh_from_db()
            self.assertEqual(product.promo_group, "jerky_5_1")
        family.promo_group = ""
        family.save()
        p1.refresh_from_db()
        self.assertEqual(p1.promo_group, "")

    def test_new_product_adopts_the_card_promo(self):
        family = make_family("F", promo_group="jerky_5_1")
        product = make_product("late", family=family, filling="x")
        product.refresh_from_db()
        self.assertEqual(product.promo_group, "jerky_5_1")

    def test_manual_promo_on_a_card_product_is_reset_to_the_card(self):
        p1, p2 = make_product("a"), make_product("b")
        make_family("F", (p1, "a", ""), (p2, "b", ""))
        p1.promo_group = "jerky_5_1"
        p1.save()
        p1.refresh_from_db()
        self.assertEqual(p1.promo_group, "")

    def test_standalone_product_keeps_its_own_promo(self):
        solo = make_product("solo", promo_group="jerky_5_1")
        solo.save()
        solo.refresh_from_db()
        self.assertEqual(solo.promo_group, "jerky_5_1")

    def test_categories_never_decide_the_promo(self):
        shelf = ProductCategory.objects.create(name="Jerky")
        product = make_product("Beef Jerky")
        product.categories.add(shelf)
        self.assertFalse(product_has_jerky_promo(product))


class ShelfIntegrityTests(TestCase):
    def run_check(self):
        out = StringIO()
        try:
            call_command("check_catalog_integrity", stdout=out)
            return 0, out.getvalue()
        except SystemExit as exc:
            return exc.code, out.getvalue()

    def test_shelf_in_no_section_is_an_error(self):
        ProductCategory.objects.create(name="Orphan")
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("C15", output)

    def test_shelf_in_two_sections_is_an_error(self):
        shelf = ProductCategory.objects.create(name="Both")
        CategoryGroup.objects.create(name="One").categories.add(shelf)
        CategoryGroup.objects.create(name="Two").categories.add(shelf)
        self.assertIn("C15", self.run_check()[1])

    def test_small_shelf_and_double_shelf_card_are_warnings(self):
        a, b = ProductCategory.objects.create(name="A"), ProductCategory.objects.create(name="B")
        CategoryGroup.objects.create(name="Section").categories.add(a, b)
        p1, p2 = make_product("x"), make_product("y")
        make_family("Two shelves", (p1, "x", ""), (p2, "y", ""), categories=[a, b])
        code, output = self.run_check()
        self.assertEqual(code, 0, output)
        self.assertIn("C14", output)
        self.assertIn("C16", output)

    def test_product_promo_differing_from_its_card_is_an_error(self):
        p1, p2 = make_product("a"), make_product("b")
        family = make_family("F", (p1, "a", ""), (p2, "b", ""), promo_group="jerky_5_1")
        Product.objects.filter(pk=p1.pk).update(promo_group="")  # bypass the signals
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("C11", output)
        self.assertIn(str(family.pk), output)


class SplitDumplingShelvesMigrationTests(TestCase):
    """Data migration 0076: "Pelmeni & Varenyky" -> Pelmeni / Varenyky / Chebureky."""

    @staticmethod
    def run_migration():
        import importlib

        from django.apps import apps

        importlib.import_module("api.migrations.0076_split_dumpling_shelves").split(apps, None)

    def test_products_cards_and_section_are_split(self):
        old = ProductCategory.objects.create(name="Pelmeni & Varenyky")
        section = CategoryGroup.objects.create(name="Pelmeni & Varenyky")
        section.categories.add(old)
        pel = make_product("Dumplings stuffed with Beef")
        var1, var2 = make_product("Varenyky stuffed with Potato"), make_product("Varenyky with Cherry")
        lazy = make_product("Lazy Varenyky with Sweet Cottage Cheese")
        che = make_product("Mini Chebureky with Pork & Beef")
        for p in (pel, var1, var2, lazy, che):
            p.categories.add(old)
        pel_card = make_family("Pelmeni (Dumplings)", (pel, "Beef", ""), categories=[old])
        var_card = make_family("Varenyky", (var1, "Potato", ""), (var2, "Cherry", ""), categories=[old])

        self.run_migration()
        self.run_migration()  # idempotent

        old.refresh_from_db()
        self.assertEqual(old.name, "Pelmeni")
        varenyky = ProductCategory.objects.get(name="Varenyky")
        chebureky = ProductCategory.objects.get(name="Chebureky")
        self.assertEqual(list(pel.categories.all()), [old])
        for p in (var1, var2, lazy):
            self.assertEqual(list(p.categories.all()), [varenyky])
        self.assertEqual(list(che.categories.all()), [chebureky])
        self.assertEqual(list(pel_card.categories.all()), [old])
        self.assertEqual(list(var_card.categories.all()), [varenyky])
        section.refresh_from_db()
        self.assertEqual(section.name, "Pelmeni, Varenyky & Chebureky")
        self.assertEqual(set(section.categories.all()), {old, varenyky, chebureky})

    def test_no_op_without_the_old_shelf(self):
        self.run_migration()
        self.assertFalse(ProductCategory.objects.exists())


class CabbageRollsAndPeppersShelvesMigrationTests(TestCase):
    """Data migration 0077: Cabbage Rolls and Stuffed Peppers leave Main Dishes."""

    @staticmethod
    def run_migration():
        import importlib

        from django.apps import apps

        importlib.import_module("api.migrations.0077_cabbage_rolls_and_peppers_shelves").split(apps, None)

    def test_cards_and_products_move_and_join_the_section(self):
        main = ProductCategory.objects.create(name="Main Dishes")
        section = CategoryGroup.objects.create(name="Ready Meals")
        section.categories.add(main)
        roll1, roll2 = make_product("Cabbage Rolls Stuffed with Beef"), make_product("Cabbage rolls stuffed with Turkey")
        pep1 = make_product("Stuffed Pepper with Beef and tomato sauce")
        pep2 = make_product("Stuffed Peppers with Meat")
        cutlet = make_product("Chicken Cutlets")
        for p in (roll1, roll2, pep1, pep2, cutlet):
            p.categories.add(main)
        roll_card = make_family("Cabbage Rolls", (roll1, "Beef", ""), (roll2, "Turkey", ""), categories=[main])
        pep_card = make_family("Stuffed Peppers", (pep1, "Beef", ""), categories=[main])

        self.run_migration()
        self.run_migration()  # idempotent

        rolls = ProductCategory.objects.get(name="Cabbage Rolls")
        peppers = ProductCategory.objects.get(name="Stuffed Peppers")
        for p in (roll1, roll2):
            self.assertEqual(list(p.categories.all()), [rolls])
        for p in (pep1, pep2):
            self.assertEqual(list(p.categories.all()), [peppers])
        self.assertEqual(list(cutlet.categories.all()), [main])
        self.assertEqual(list(roll_card.categories.all()), [rolls])
        self.assertEqual(list(pep_card.categories.all()), [peppers])
        self.assertEqual(set(section.categories.all()), {main, rolls, peppers})

    def test_no_op_without_main_dishes(self):
        self.run_migration()
        self.assertFalse(ProductCategory.objects.exists())


class FrozenShelfTests(TestCase):
    """``ProductFamily.frozen_categories``: one card, frozen versions on their own shelf."""

    def setUp(self):
        self.main = ProductCategory.objects.create(name="Main Dishes")
        self.marinated = ProductCategory.objects.create(name="Marinated Meat for Grill")
        self.fresh = make_product("Beef Cutlets")
        self.frozen = make_product("Beef Cutlets", storage=Product.Storage.FROZEN)
        self.card = make_family(
            "Cutlets", (self.fresh, "Beef", ""), (self.frozen, "Beef", ""), categories=[self.main]
        )

    def shelves(self, product):
        return list(product.categories.all())

    def test_without_frozen_shelf_every_version_follows_the_card(self):
        self.assertEqual(self.shelves(self.fresh), [self.main])
        self.assertEqual(self.shelves(self.frozen), [self.main])

    def test_frozen_shelf_takes_only_frozen_versions(self):
        self.card.frozen_categories.set([self.marinated])
        self.assertEqual(self.shelves(self.fresh), [self.main])
        self.assertEqual(self.shelves(self.frozen), [self.marinated])

    def test_manual_edit_and_storage_change_are_reset_to_the_right_shelf(self):
        self.card.frozen_categories.set([self.marinated])
        self.frozen.categories.set([self.main])  # reverted by the signal
        self.assertEqual(self.shelves(self.frozen), [self.marinated])
        self.frozen.storage = Product.Storage.READY
        self.frozen.filling = "Beef 2"
        self.frozen.save()
        self.assertEqual(self.shelves(self.frozen), [self.main])

    def test_migration_0079_moves_frozen_versions_and_solo_products(self):
        import importlib

        from django.apps import apps

        solo = make_product("Lazy Chicken Kyiv Cutlets", storage=Product.Storage.FROZEN)
        solo.categories.add(self.main)
        stew = make_product("Beef Goulash")
        stew.categories.add(self.main)
        module = importlib.import_module("api.migrations.0079_frozen_cutlets_to_marinated_shelf")
        module.move_frozen(apps, None)
        module.move_frozen(apps, None)  # idempotent

        self.assertEqual(list(self.card.frozen_categories.all()), [self.marinated])
        self.assertEqual(self.shelves(self.fresh), [self.main])
        self.assertEqual(self.shelves(self.frozen), [self.marinated])
        self.assertEqual(self.shelves(solo), [self.marinated])
        self.assertEqual(self.shelves(stew), [self.main])


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class SizeOnlyCollapseTests(TestCase):
    """``collapse_variants=size``: one card only where versions differ by size alone."""

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.salad_1kg = make_product("Carrot Salad 1 kg", base_price=Decimal("10.00"))
        self.salad_500 = make_product("Carrot Salad 500 g", base_price=Decimal("6.00"))
        make_family("Carrot Salad", (self.salad_1kg, "", "1 kg"), (self.salad_500, "", "500 g"))
        self.beef = make_product("Pelmeni Beef", Product.Storage.FROZEN)
        self.pork = make_product("Pelmeni Pork", Product.Storage.FROZEN)
        make_family("Pelmeni", (self.beef, "Beef", ""), (self.pork, "Pork", ""))
        self.bun_meat = make_product("Bun Meat")
        self.bun_meat_mini = make_product("Bun Meat Mini")
        self.bun_apple = make_product("Bun Apple")
        make_family(
            "Buns",
            (self.bun_meat, "Meat", "Regular"),
            (self.bun_meat_mini, "Meat", "Mini"),
            (self.bun_apple, "Apple", "Regular"),
        )

    def rows(self):
        response = self.client.get("/api/products/?limit=100&no_cache=1&collapse_variants=size")
        self.assertEqual(response.status_code, 200)
        return {r["id"]: r for r in response.json()["results"]}

    def test_size_only_dish_is_one_card_with_its_sizes(self):
        rows = self.rows()
        salads = [pid for pid in rows if pid in (self.salad_1kg.id, self.salad_500.id)]
        self.assertEqual(len(salads), 1)
        options = rows[salads[0]]["options"]
        self.assertEqual({o["size"] for o in options}, {"1 kg", "500 g"})

    def test_fillings_and_mixed_dishes_stay_separate_without_options(self):
        rows = self.rows()
        for product in (self.beef, self.pork, self.bun_meat, self.bun_meat_mini, self.bun_apple):
            self.assertIn(product.id, rows)
            self.assertEqual(rows[product.id]["options"], [])

    def test_no_size_only_dish_lists_every_product(self):
        self.salad_500.active = False
        self.salad_500.save()
        rows = self.rows()
        self.assertIn(self.salad_1kg.id, rows)
        self.assertIn(self.beef.id, rows)

    def test_category_tile_counts_the_sizes_of_a_dish_once(self):
        shelf = ProductCategory.objects.create(name="Salads")
        for product in (self.salad_1kg, self.salad_500, self.beef):
            product.categories.add(shelf)
        row = next(c for c in self.client.get("/api/categories/").json() if c["id"] == shelf.id)
        self.assertEqual(row["products_count"], 2)  # the salad card + Pelmeni Beef

    def test_price_sort_works(self):
        response = self.client.get(
            "/api/products/?limit=100&no_cache=1&collapse_variants=size&sort=price_asc"
        )
        self.assertEqual(response.status_code, 200)
