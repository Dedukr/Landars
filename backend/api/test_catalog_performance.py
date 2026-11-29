"""
Catalogue performance guarantees: constant query counts, HTTP validators, search that
understands cards and shelves, and cache invalidation that really refreshes the shop.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from api.cache_utils import get_products_cache_generation
from api.models import (
    Order,
    OrderItem,
    Product,
    ProductCategory,
    ProductFamily,
    ProductImage,
    ProductReview,
)
from api.serializers import ReviewPublicSerializer, verified_review_ids

User = get_user_model()

LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "catalog-performance-tests",
    }
}


def make_product(name, storage=Product.Storage.READY, **kwargs):
    kwargs.setdefault("base_price", Decimal("10.00"))
    return Product.objects.create(name=name, storage=storage, **kwargs)


def make_card(name, fillings, shelf=None, storage=Product.Storage.FROZEN):
    """A family with one SKU per filling, each with a photo, on ``shelf``."""
    family = ProductFamily.objects.create(name=name)
    if shelf is not None:
        family.categories.set([shelf])
    products = []
    for filling in fillings:
        product = make_product(f"{name} with {filling}", storage, family=family, filling=filling)
        ProductImage.objects.create(product=product, image_url=f"https://cdn.test/{product.pk}.jpg")
        products.append(product)
    return family, products


@override_settings(CACHES=LOCMEM)
class ListingQueryCountTests(TestCase):
    """A page of cards costs the same few queries whatever the number of cards."""

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.shelf = ProductCategory.objects.create(name="Mains")

    def query_count(self, url):
        cache.clear()
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return len(ctx)

    def test_collapsed_listing_does_not_query_per_card(self):
        url = "/api/products/?limit=50&collapse_variants=1&sort=sales_desc"
        for i in range(3):
            make_card(f"Dish {i}", ["Beef", "Pork"], self.shelf)
        few = self.query_count(url)
        for i in range(3, 15):
            make_card(f"Dish {i}", ["Beef", "Pork"], self.shelf)
        many = self.query_count(url)

        self.assertEqual(few, many)
        self.assertLessEqual(many, 12)

    def test_plain_listing_does_not_query_per_product(self):
        url = "/api/products/?limit=50"
        for i in range(2):
            make_card(f"Dish {i}", ["Beef", "Pork"], self.shelf)
        few = self.query_count(url)
        for i in range(2, 10):
            make_card(f"Dish {i}", ["Beef", "Pork"], self.shelf)
        self.assertEqual(self.query_count(url), few)

    def test_listing_still_carries_photos_and_shelves(self):
        make_card("Dish", ["Beef", "Pork"], self.shelf)
        cache.clear()
        row = self.client.get("/api/products/?collapse_variants=1").json()["results"][0]
        self.assertEqual(row["categories"], ["Mains"])
        self.assertTrue(row["primary_image"].startswith("https://cdn.test/"))
        self.assertEqual(len(row["options"]), 2)


@override_settings(CACHES=LOCMEM)
class ProductDetailCacheTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.family, (self.beef, self.pork) = make_card("Pelmeni", ["Beef", "Pork"])

    def url(self, product=None):
        return f"/api/products/{(product or self.beef).pk}/"

    def test_second_request_is_served_without_database_queries(self):
        self.client.get(self.url())
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(ctx), 0)

    def test_payload_has_the_card_and_all_versions(self):
        data = self.client.get(self.url()).json()
        self.assertEqual(data["family"]["name"], "Pelmeni")
        self.assertEqual({o["filling"] for o in data["options"]}, {"Beef", "Pork"})

    def test_cold_detail_is_a_handful_of_queries(self):
        with CaptureQueriesContext(connection) as ctx:
            self.client.get(self.url())
        self.assertLessEqual(len(ctx), 8)

    def test_product_change_refreshes_the_cached_card(self):
        self.assertEqual(self.client.get(self.url()).json()["price"], "10.00")
        self.beef.base_price = Decimal("12.50")
        self.beef.save()
        self.assertEqual(self.client.get(self.url()).json()["price"], "12.50")

    def test_changing_a_sibling_refreshes_the_options_of_every_version(self):
        before = self.client.get(self.url()).json()
        self.assertEqual({o["price"] for o in before["options"]}, {"10.00"})
        self.pork.base_price = Decimal("14.00")
        self.pork.save()
        after = self.client.get(self.url()).json()
        self.assertEqual({o["price"] for o in after["options"]}, {"10.00", "14.00"})

    def test_family_rename_refreshes_the_cached_card(self):
        self.client.get(self.url())
        self.family.name = "Dumplings"
        self.family.save()
        self.assertEqual(self.client.get(self.url()).json()["family"]["name"], "Dumplings")

    def test_unknown_or_inactive_product_is_404_and_not_cacheable(self):
        self.pork.active = False
        self.pork.save()
        for pk in (self.pork.pk, 999999):
            response = self.client.get(f"/api/products/{pk}/")
            self.assertEqual(response.status_code, 404)
            self.assertNotIn("public", response.get("Cache-Control", ""))


@override_settings(CACHES=LOCMEM)
class CatalogHttpCacheTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.shelf = ProductCategory.objects.create(name="Mains")
        self.family, (self.beef, _) = make_card("Pelmeni", ["Beef", "Pork"], self.shelf)

    def test_listing_and_detail_carry_validators_and_cache_control(self):
        for url in ("/api/products/?collapse_variants=1", f"/api/products/{self.beef.pk}/"):
            response = self.client.get(url)
            cache_control = response["Cache-Control"]
            self.assertIn("public", cache_control)
            self.assertIn("max-age=30", cache_control)
            self.assertIn("stale-while-revalidate=300", cache_control)
            self.assertTrue(response["ETag"].startswith('W/"'))

    def test_matching_etag_gets_an_empty_304_without_queries(self):
        for url in ("/api/products/?collapse_variants=1", f"/api/products/{self.beef.pk}/"):
            etag = self.client.get(url)["ETag"]
            with CaptureQueriesContext(connection) as ctx:
                response = self.client.get(url, HTTP_IF_NONE_MATCH=etag)
            self.assertEqual(response.status_code, 304, url)
            self.assertEqual(response.content, b"")
            self.assertEqual(len(ctx), 0)
            self.assertEqual(response["ETag"], etag)

    def test_etag_changes_when_the_catalogue_changes(self):
        url = "/api/products/?collapse_variants=1"
        etag = self.client.get(url)["ETag"]
        self.beef.base_price = Decimal("99.00")
        self.beef.save()
        response = self.client.get(url, HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response["ETag"], etag)

    def test_different_queries_have_different_etags(self):
        a = self.client.get("/api/products/?limit=5")["ETag"]
        b = self.client.get("/api/products/?limit=6")["ETag"]
        self.assertNotEqual(a, b)

    def test_no_cache_requests_are_not_marked_cacheable(self):
        response = self.client.get("/api/products/?no_cache=1")
        self.assertNotIn("public", response.get("Cache-Control", ""))

    def test_category_lists_are_browser_cacheable(self):
        for url in ("/api/categories/", "/api/category-groups/"):
            self.assertIn("max-age=30", self.client.get(url)["Cache-Control"])


@override_settings(CACHES=LOCMEM)
class SearchTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.mains = ProductCategory.objects.create(name="Main Dishes")
        self.desserts = ProductCategory.objects.create(name="Desserts")
        self.pelmeni, (self.beef, self.lamb) = make_card(
            "Pelmeni (Dumplings)", ["Beef", "Lamb"], self.mains
        )
        # SKU names no longer contain the word "pelmeni": the card's name must match.
        Product.objects.filter(pk__in=[self.beef.pk, self.lamb.pk]).update(
            name="Dumplings stuffed with Beef"
        )
        Product.objects.filter(pk=self.lamb.pk).update(name="Dumplings stuffed with Lamb")
        self.cake, _ = make_card("Honey Cake", ["Classic", "Berry"], self.desserts, Product.Storage.READY)
        self.single = make_product("Plain Soup")
        self.single.categories.set([self.mains, self.desserts])  # on two shelves

    def names(self, query):
        cache.clear()
        data = self.client.get(f"/api/products/?collapse_variants=1&{query}").json()
        return {row["family"]["name"] if row["family"] else row["name"] for row in data["results"]}

    def test_matches_product_name(self):
        self.assertEqual(self.names("search=plain"), {"Plain Soup"})

    def test_matches_the_cards_name(self):
        self.assertEqual(self.names("search=pelmeni"), {"Pelmeni (Dumplings)"})

    def test_matches_filling(self):
        self.assertEqual(self.names("search=lamb"), {"Pelmeni (Dumplings)"})

    def test_matches_shelf_name(self):
        self.assertEqual(self.names("search=desserts"), {"Honey Cake", "Plain Soup"})

    def test_matches_storage(self):
        self.assertEqual(self.names("search=frozen"), {"Pelmeni (Dumplings)"})

    def test_every_term_must_match(self):
        self.assertEqual(self.names("search=pelmeni+lamb"), {"Pelmeni (Dumplings)"})
        self.assertEqual(self.names("search=pelmeni+cake"), set())

    def test_product_on_two_shelves_is_one_result(self):
        cache.clear()
        data = self.client.get("/api/products/?collapse_variants=1&search=dishes").json()
        self.assertEqual(data["count"], 2)  # Pelmeni + Plain Soup, each once
        plain = self.client.get("/api/products/?search=dishes").json()
        ids = [row["id"] for row in plain["results"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_no_match_is_empty(self):
        self.assertEqual(self.names("search=zzz"), set())


@override_settings(CACHES=LOCMEM)
class CacheInvalidationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.shelf = ProductCategory.objects.create(name="Mains")

    def test_changing_a_standalone_products_shelf_refreshes_listings(self):
        product = make_product("Borscht")
        before = get_products_cache_generation()
        product.categories.add(self.shelf)
        self.assertGreater(get_products_cache_generation(), before)

    def test_shelf_edit_shows_up_in_the_cached_listing(self):
        client = APIClient()
        product = make_product("Borscht")
        self.assertEqual(client.get("/api/products/").json()["results"][0]["categories"], [])
        product.categories.add(self.shelf)
        self.assertEqual(
            client.get("/api/products/").json()["results"][0]["categories"], ["Mains"]
        )


@override_settings(CACHES=LOCMEM)
class ReviewQueryTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.family, self.products = make_card("Pelmeni", ["Beef", "Pork", "Lamb"])
        self.users = []

    def add_review(self, index, bought=True, same_card=True):
        user = User.objects.create_user(
            name=f"U{index}", email=f"u{index}@perf.test", password="x"
        )
        product = self.products[index % len(self.products)]
        if bought:
            bought_product = (
                self.products[(index + 1) % len(self.products)] if same_card else None
            )
            order = Order.objects.create(customer=user, status="paid")
            if bought_product is not None:
                OrderItem.objects.create(order=order, product=bought_product, quantity=1)
            else:
                OrderItem.objects.create(
                    order=order,
                    product=None,
                    quantity=1,
                    item_name="Something else",
                    item_price=Decimal("10.00"),
                )
        ProductReview.objects.create(product=product, user=user, rating=5, comment=f"r{index}")
        return user

    def get_reviews(self):
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get(f"/api/products/{self.products[0].pk}/reviews/")
        self.assertEqual(response.status_code, 200)
        return response.json(), len(ctx)

    def test_review_list_queries_do_not_grow_with_review_count(self):
        for i in range(2):
            self.add_review(i)
        _, few = self.get_reviews()
        for i in range(2, 12):
            self.add_review(i)
        data, many = self.get_reviews()
        self.assertEqual(len(data), 12)
        self.assertEqual(few, many)

    def test_batched_verified_flag_matches_the_single_review_rule(self):
        self.add_review(0, bought=True)  # bought another version of the same card
        self.add_review(1, bought=False)  # never ordered
        self.add_review(2, bought=True, same_card=False)  # ordered something unrelated
        reviews = list(
            ProductReview.objects.select_related("user", "product").order_by("id")
        )
        batched = verified_review_ids(reviews)
        single = {
            r.id
            for r in reviews
            if ReviewPublicSerializer(r).data["is_verified_purchase"]
        }
        self.assertEqual(batched, single)
        self.assertEqual(batched, {reviews[0].id})

    def test_review_without_a_product_is_not_verified(self):
        user = User.objects.create_user(name="S", email="shop@perf.test", password="x")
        review = ProductReview.objects.create(product=None, user=user, rating=5, comment="ok")
        self.assertEqual(verified_review_ids([review]), set())


@override_settings(CACHES=LOCMEM)
class CollapsedSortTests(TestCase):
    """Every sort works on the one-card-per-dish listing the shop uses."""

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        shelf = ProductCategory.objects.create(name="Mains")
        make_card("Cheap Dish", ["Beef", "Pork"], shelf).__class__  # noqa: B018
        _, (dear, _) = make_card("Dear Dish", ["Beef", "Pork"], shelf)
        Product.objects.filter(family=dear.family).update(base_price=Decimal("30.00"))
        make_product("Lone Dish", base_price=Decimal("20.00"))

    def names(self, sort):
        data = self.client.get(f"/api/products/?collapse_variants=1&sort={sort}&no_cache=1").json()
        return [row["family"]["name"] if row["family"] else row["name"] for row in data["results"]]

    def test_every_sort_answers_200(self):
        for sort in (
            "name_asc",
            "name_desc",
            "price_asc",
            "price_desc",
            "created_at_asc",
            "created_at_desc",
            "sales_asc",
            "sales_desc",
            "category_asc",
        ):
            response = self.client.get(f"/api/products/?collapse_variants=1&sort={sort}&no_cache=1")
            self.assertEqual(response.status_code, 200, sort)
            self.assertEqual(response.json()["count"], 3, sort)

    def test_price_sorts_order_by_price(self):
        self.assertEqual(self.names("price_asc"), ["Cheap Dish", "Lone Dish", "Dear Dish"])
        self.assertEqual(self.names("price_desc"), ["Dear Dish", "Lone Dish", "Cheap Dish"])


@override_settings(CACHES=LOCMEM)
class CategoryCountFreshnessTests(TestCase):
    """Shelf counts come from a one-hour cache; product edits must refresh it."""

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.shelf = ProductCategory.objects.create(name="Mains")

    def count(self):
        rows = self.client.get("/api/categories/").json()
        return next(r["products_count"] for r in rows if r["id"] == self.shelf.id)

    def test_adding_and_switching_off_a_product_updates_the_shelf_count(self):
        self.assertEqual(self.count(), 0)
        product = make_product("Borscht")
        product.categories.add(self.shelf)
        self.assertEqual(self.count(), 1)
        product.active = False
        product.save()
        self.assertEqual(self.count(), 0)

    def test_deleting_a_product_updates_the_shelf_count(self):
        product = make_product("Borscht")
        product.categories.add(self.shelf)
        self.assertEqual(self.count(), 1)
        product.delete()
        self.assertEqual(self.count(), 0)


@override_settings(CACHES=LOCMEM)
class SearchRelevanceTests(TestCase):
    """The dish a visitor typed comes before dishes that merely sit on a matching shelf."""

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        shelf = ProductCategory.objects.create(name="Pelmeni & Varenyky")
        # Alphabetically earlier than "Pelmeni", but only matches through its shelf.
        make_card("Chebureky", ["Meat", "Cheese"], shelf)
        make_card("Pelmeni (Dumplings)", ["Beef", "Lamb"], shelf)
        make_card("Varenyky", ["Potato", "Cherry"], shelf)

    def names(self, query):
        cache.clear()
        data = self.client.get(f"/api/products/?collapse_variants=1&search=pelmeni&{query}").json()
        return [row["family"]["name"] if row["family"] else row["name"] for row in data["results"]]

    def test_the_named_dish_comes_first_whatever_the_sort(self):
        for sort in ("name_asc", "name_desc", "sales_desc", "price_asc", "category_asc", ""):
            self.assertEqual(self.names(f"sort={sort}")[0], "Pelmeni (Dumplings)", sort)

    def test_the_rest_keep_the_chosen_order_and_nothing_is_lost_or_duplicated(self):
        names = self.names("sort=name_asc")
        self.assertEqual(names, ["Pelmeni (Dumplings)", "Chebureky", "Varenyky"])
        self.assertEqual(self.names("sort=name_desc"), ["Pelmeni (Dumplings)", "Varenyky", "Chebureky"])
