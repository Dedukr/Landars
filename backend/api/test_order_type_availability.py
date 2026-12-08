"""
Product availability by order type (regular / Christmas / New Year).

``Product.available_for`` says which order types may include a product. The order type
is the cart's holiday event, matched by the event's theme (never a date). The server
decides: listings, cart changes, payment intents and checkout all enforce it.
"""

from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from rest_framework import status

from api import test_holiday_orders as base
from api.test_family_card_admin import PLAIN_STATIC, management, version
from api.models import (
    CartItem,
    HolidayEvent,
    Order,
    Product,
    ProductCategory,
    ProductFamily,
)
from api.services.holidays import (
    PRODUCT_UNAVAILABLE_CODE,
    UNAVAILABLE_ITEMS_CODE,
    UNAVAILABLE_CODE,
)

AvailableFor = Product.AvailableFor


class OrderTypeTestCase(base.HolidayTestCase):
    """Christmas and New Year are both open; one product for every availability."""

    def setUp(self):
        super().setUp()
        self.new_year.active = True
        self.new_year.save()

        self.shelf = ProductCategory.objects.create(name="Sweets")

        def make(name, available_for, price="10.00"):
            product = Product.objects.create(
                name=name,
                base_price=Decimal(price),
                holiday_fee=Decimal("0"),
                available_for=available_for,
            )
            product.categories.add(self.shelf)
            return product

        self.everyday = make("Everyday Dumplings", AvailableFor.ALL)
        self.xmas_cake = make("Christmas Cake", AvailableFor.CHRISTMAS, "20.00")
        self.ny_salad = make("New Year Salad", AvailableFor.NEW_YEAR, "15.00")
        self.festive_box = make("Festive Box", AvailableFor.CHRISTMAS_NEW_YEAR, "30.00")

    def list_names(self, event=None, **params):
        if event is not None:
            params["holiday_event"] = event.id
        resp = self.client.get(reverse("product-list"), params)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        return {row["name"] for row in resp.data["results"]}

    def add(self, product, quantity=1, **extra):
        return self.client.post(
            reverse("cart"),
            {"product_id": product.id, "quantity": quantity, **extra},
            format="json",
        )

    def set_order_type(self, event, **extra):
        payload = {"holiday_event": event.id if event else None, **extra}
        return self.put_cart(payload)


class DefaultAvailabilityTests(OrderTypeTestCase):
    def test_new_products_default_to_regular_orders_only(self):
        soup = Product.objects.create(name="New Soup", base_price=Decimal("5.00"))
        self.assertEqual(soup.available_for, AvailableFor.REGULAR)
        self.assertIn("New Soup", self.list_names())
        self.assertNotIn("New Soup", self.list_names(self.christmas))
        self.assertNotIn("New Soup", self.list_names(self.new_year))

    def test_products_set_to_all_orders_show_in_every_order_type(self):
        self.assertEqual(self.pierogi.available_for, AvailableFor.ALL)
        for event in (None, self.christmas, self.new_year):
            self.assertIn("Pierogi", self.list_names(event))


class ListingTests(OrderTypeTestCase):
    def test_regular_orders_show_only_the_standard_range(self):
        self.assertEqual(self.list_names(), {"Pierogi", "Everyday Dumplings"})

    def test_christmas_adds_christmas_and_shared_festive_products(self):
        self.assertEqual(
            self.list_names(self.christmas),
            {"Pierogi", "Everyday Dumplings", "Christmas Cake", "Festive Box"},
        )

    def test_new_year_adds_new_year_and_shared_festive_products(self):
        self.assertEqual(
            self.list_names(self.new_year),
            {"Pierogi", "Everyday Dumplings", "New Year Salad", "Festive Box"},
        )

    def test_closed_or_unknown_event_lists_like_a_regular_order(self):
        regular = self.list_names()
        self.new_year.active = False
        self.new_year.save()
        self.assertEqual(self.list_names(self.new_year), regular)
        self.assertEqual(
            self.client.get(
                reverse("product-list"), {"holiday_event": 99999}
            ).data["count"],
            len(regular),
        )
        self.assertEqual(
            self.client.get(
                reverse("product-list"), {"holiday_event": "abc"}
            ).data["count"],
            len(regular),
        )

    def test_closing_an_event_refreshes_cached_listings(self):
        self.assertIn("Christmas Cake", self.list_names(self.christmas))
        self.christmas.active = False
        self.christmas.save()
        self.assertNotIn("Christmas Cake", self.list_names(self.christmas))

    def test_inactive_products_stay_hidden(self):
        self.xmas_cake.active = False
        self.xmas_cake.save()
        self.assertNotIn("Christmas Cake", self.list_names(self.christmas))

    def test_listing_exposes_the_availability_for_the_festive_label(self):
        resp = self.client.get(
            reverse("product-list"), {"holiday_event": self.christmas.id}
        )
        by_name = {row["name"]: row for row in resp.data["results"]}
        self.assertEqual(by_name["Christmas Cake"]["available_for"], "christmas")
        self.assertEqual(by_name["Pierogi"]["available_for"], "all")


class DiscoveryFilterTests(OrderTypeTestCase):
    """Category, search, price and sort filters work inside the order type."""

    def test_search_respects_the_order_type(self):
        self.assertEqual(self.list_names(search="cake"), set())
        self.assertEqual(self.list_names(self.christmas, search="cake"), {"Christmas Cake"})
        self.assertEqual(self.list_names(self.new_year, search="cake"), set())

    def test_category_filter_respects_the_order_type(self):
        self.assertEqual(
            self.list_names(categories=str(self.shelf.id)), {"Everyday Dumplings"}
        )
        self.assertEqual(
            self.list_names(self.new_year, categories=str(self.shelf.id)),
            {"Everyday Dumplings", "New Year Salad", "Festive Box"},
        )

    def test_price_filter_and_sort_respect_the_order_type(self):
        resp = self.client.get(
            reverse("product-list"),
            {
                "holiday_event": self.christmas.id,
                "price_min": "15",
                "sort": "price_desc",
                "categories": str(self.shelf.id),
            },
        )
        self.assertEqual(
            [row["name"] for row in resp.data["results"]],
            ["Festive Box", "Christmas Cake"],
        )

    def test_collapsed_cards_pick_a_version_that_can_be_ordered(self):
        family = ProductFamily.objects.create(name="Dumplings")
        everyday = Product.objects.create(
            name="Potato Dumplings",
            family=family,
            filling="Potato",
            base_price=Decimal("8.00"),
            available_for=AvailableFor.ALL,
            sold_quantity=1,
        )
        festive = Product.objects.create(
            name="Festive Dumplings",
            family=family,
            filling="Cranberry",
            base_price=Decimal("9.00"),
            available_for=AvailableFor.CHRISTMAS,
            sold_quantity=500,  # the best seller would normally represent the card
        )
        params = {"collapse_variants": "1", "search": "dumplings"}

        regular = self.client.get(reverse("product-list"), params).data["results"]
        card = next(row for row in regular if row["id"] == everyday.id)
        self.assertEqual([o["id"] for o in card["options"]], [])  # single version left

        christmas = self.client.get(
            reverse("product-list"), {**params, "holiday_event": self.christmas.id}
        ).data["results"]
        card = next(row for row in christmas if row.get("family"))
        self.assertEqual(card["id"], festive.id)
        self.assertEqual(
            {o["id"] for o in card["options"]}, {everyday.id, festive.id}
        )

        new_year = self.client.get(
            reverse("product-list"), {**params, "holiday_event": self.new_year.id}
        ).data["results"]
        self.assertNotIn(festive.id, {row["id"] for row in new_year})

    def test_product_detail_lists_every_version_with_its_availability(self):
        family = ProductFamily.objects.create(name="Dumplings")
        a = Product.objects.create(
            name="A",
            family=family,
            filling="Potato",
            base_price=Decimal("8.00"),
            available_for=AvailableFor.ALL,
        )
        b = Product.objects.create(
            name="B",
            family=family,
            filling="Cranberry",
            base_price=Decimal("9.00"),
            available_for=AvailableFor.NEW_YEAR,
        )
        resp = self.client.get(reverse("product-detail", args=[a.id]))
        self.assertEqual(resp.data["available_for"], "all")
        by_id = {o["id"]: o["available_for"] for o in resp.data["options"]}
        self.assertEqual(by_id, {a.id: "all", b.id: "new_year"})

    def test_category_counts_match_the_regular_listing(self):
        resp = self.client.get(reverse("category-list"))
        shelf = next(row for row in resp.data if row["id"] == self.shelf.id)
        self.assertEqual(shelf["products_count"], 1)  # only "Everyday Dumplings"


class CartAddTests(OrderTypeTestCase):
    def test_direct_api_cannot_add_a_festive_product_to_a_regular_cart(self):
        resp = self.add(self.xmas_cake)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(resp.data["code"], PRODUCT_UNAVAILABLE_CODE)
        self.assertIn("regular orders", resp.data["error"])
        self.assertFalse(CartItem.objects.filter(cart=self.cart).exists())

    def test_festive_product_needs_a_matching_festive_order_type(self):
        self.set_order_type(self.new_year)
        self.assertEqual(self.add(self.xmas_cake).status_code, 400)
        self.assertEqual(self.add(self.ny_salad).status_code, 201)
        self.assertEqual(self.add(self.festive_box).status_code, 201)
        self.assertEqual(self.add(self.everyday).status_code, 201)

        self.set_order_type(self.christmas, remove_unavailable=True)
        self.assertEqual(self.add(self.xmas_cake).status_code, 201)

    def test_closed_event_adds_like_a_regular_order(self):
        self.set_order_type(self.christmas)
        self.christmas.active = False
        self.christmas.save()
        resp = self.add(self.xmas_cake)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(resp.data["code"], PRODUCT_UNAVAILABLE_CODE)

    def test_a_product_restricted_after_adding_cannot_grow_but_can_shrink(self):
        self.cart.items.create(product=self.everyday, quantity=3)
        self.everyday.available_for = AvailableFor.CHRISTMAS
        self.everyday.save()

        more = self.add(self.everyday, 5, replace=True)
        self.assertEqual(more.status_code, status.HTTP_400_BAD_REQUEST)
        patch_more = self.client.patch(
            reverse("cart"),
            {"product_id": self.everyday.id, "quantity": 9},
            format="json",
        )
        self.assertEqual(patch_more.status_code, status.HTTP_400_BAD_REQUEST)

        less = self.add(self.everyday, 1, replace=True)
        self.assertEqual(less.status_code, status.HTTP_201_CREATED)
        patch_less = self.client.patch(
            reverse("cart"),
            {"product_id": self.everyday.id, "quantity": 0},
            format="json",
        )
        self.assertEqual(patch_less.status_code, status.HTTP_200_OK)
        self.assertFalse(CartItem.objects.filter(cart=self.cart).exists())

    def test_regular_cart_flow_is_unchanged(self):
        self.assertEqual(self.add(self.pierogi, 2).status_code, 201)
        resp = self.client.get(reverse("cart"))
        self.assertEqual(resp.data["items"][0]["quantity"], "2.00")
        self.assertEqual(resp.data["unavailable_items"], [])


class OrderTypeSwitchTests(OrderTypeTestCase):
    def test_switching_with_only_compatible_items_needs_no_confirmation(self):
        self.cart.items.create(product=self.everyday, quantity=3)
        self.cart.items.create(product=self.pierogi, quantity=2)

        resp = self.set_order_type(self.christmas)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["holiday_event"]["id"], self.christmas.id)
        quantities = {
            item["product"]: item["quantity"] for item in resp.data["items"]
        }
        self.assertEqual(
            quantities, {self.everyday.id: "3.00", self.pierogi.id: "2.00"}
        )

    def test_switching_to_regular_with_festive_items_asks_first(self):
        self.set_order_type(self.christmas)
        self.cart.items.create(product=self.xmas_cake, quantity=2)
        self.cart.items.create(product=self.everyday, quantity=4)

        resp = self.set_order_type(None)
        self.assertEqual(resp.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(resp.data["code"], UNAVAILABLE_ITEMS_CODE)
        self.assertEqual(
            [row["product_id"] for row in resp.data["unavailable_items"]],
            [self.xmas_cake.id],
        )
        self.assertIn("Christmas Cake", resp.data["error"])
        # Nothing was changed or removed.
        self.cart.refresh_from_db()
        self.assertEqual(self.cart.holiday_event, self.christmas)
        self.assertEqual(self.cart.items.count(), 2)

    def test_confirming_removes_only_the_incompatible_items(self):
        self.set_order_type(self.christmas)
        self.cart.items.create(product=self.xmas_cake, quantity=2)
        self.cart.items.create(product=self.festive_box, quantity=1)
        self.cart.items.create(product=self.everyday, quantity=4)

        resp = self.set_order_type(self.new_year, remove_unavailable=True)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["holiday_event"]["id"], self.new_year.id)
        quantities = {
            item["product"]: item["quantity"] for item in resp.data["items"]
        }
        self.assertEqual(
            quantities, {self.festive_box.id: "1.00", self.everyday.id: "4.00"}
        )
        self.assertEqual(resp.data["unavailable_items"], [])

    def test_confirmed_switch_to_regular_clears_the_event(self):
        self.set_order_type(self.new_year)
        self.cart.items.create(product=self.ny_salad, quantity=1)
        resp = self.set_order_type(None, remove_unavailable=True)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertIsNone(resp.data["holiday_event"])
        self.assertEqual(resp.data["items"], [])

    def test_a_refused_switch_with_a_bad_coupon_removes_nothing(self):
        self.set_order_type(self.christmas)
        self.cart.items.create(product=self.xmas_cake, quantity=1)
        resp = self.set_order_type(None, remove_unavailable=True, coupon_code="nope")
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.cart.refresh_from_db()
        self.assertEqual(self.cart.holiday_event, self.christmas)
        self.assertEqual(self.cart.items.count(), 1)

    def test_choosing_the_current_order_type_again_changes_nothing(self):
        self.set_order_type(self.christmas)
        self.cart.items.create(product=self.xmas_cake, quantity=1)
        resp = self.set_order_type(self.christmas)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(self.cart.items.count(), 1)

    def test_closed_event_is_still_refused_before_any_item_check(self):
        self.new_year.active = False
        self.new_year.save()
        self.cart.items.create(product=self.xmas_cake, quantity=1)
        resp = self.set_order_type(self.new_year)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(resp.data["code"], UNAVAILABLE_CODE)

    def test_cart_reports_lines_that_stopped_being_available(self):
        self.set_order_type(self.christmas)
        self.cart.items.create(product=self.xmas_cake, quantity=2)
        self.xmas_cake.available_for = AvailableFor.NEW_YEAR
        self.xmas_cake.save()

        resp = self.client.get(reverse("cart"))
        self.assertEqual(
            [row["product_id"] for row in resp.data["unavailable_items"]],
            [self.xmas_cake.id],
        )


class CheckoutTests(OrderTypeTestCase):
    def test_festive_order_checks_out_with_its_rate(self):
        self.set_order_type(self.christmas)
        self.cart.items.create(product=self.xmas_cake, quantity=2)  # 40.00
        resp = self.checkout()
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)
        order = Order.objects.get(pk=resp.data["id"])
        self.assertEqual(order.holiday_event, self.christmas)
        self.assertEqual(order.holiday_fee, Decimal("15"))
        self.assertEqual(order.items.get().product, self.xmas_cake)

    def test_incompatible_order_is_refused_even_if_the_cart_was_forged(self):
        # Rows written behind the API's back (stale client, admin edit, direct DB).
        self.cart.items.create(product=self.xmas_cake, quantity=1)
        resp = self.checkout()
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(resp.data["code"], PRODUCT_UNAVAILABLE_CODE)
        self.assertEqual(
            [row["product_id"] for row in resp.data["unavailable_items"]],
            [self.xmas_cake.id],
        )
        self.assertFalse(Order.objects.filter(customer=self.user).exists())
        self.assertTrue(self.cart.items.exists())  # the basket is untouched

    def test_product_restricted_after_adding_is_refused_at_checkout(self):
        self.set_order_type(self.christmas)
        self.add(self.xmas_cake)
        self.xmas_cake.available_for = AvailableFor.NEW_YEAR
        self.xmas_cake.save()
        resp = self.checkout()
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(resp.data["code"], PRODUCT_UNAVAILABLE_CODE)
        self.assertIn("Christmas orders", resp.data["error"])

    def test_wrong_festive_type_is_refused(self):
        self.set_order_type(self.new_year)
        self.cart.items.create(product=self.xmas_cake, quantity=1)
        resp = self.checkout()
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(resp.data["code"], PRODUCT_UNAVAILABLE_CODE)

    def test_closed_event_reports_the_closed_event_first(self):
        self.set_order_type(self.christmas)
        self.cart.items.create(product=self.xmas_cake, quantity=1)
        self.christmas.active = False
        self.christmas.save()
        resp = self.checkout()
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(resp.data["code"], UNAVAILABLE_CODE)

    def test_regular_checkout_is_unchanged(self):
        self.cart.items.create(product=self.pierogi, quantity=1)
        resp = self.checkout()
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)
        order = Order.objects.get(pk=resp.data["id"])
        self.assertIsNone(order.holiday_event)
        self.assertEqual(order.holiday_fee, Decimal("0"))

    def test_payment_intent_is_not_created_for_an_incompatible_basket(self):
        self.cart.items.create(product=self.xmas_cake, quantity=1)
        with patch("api.payments.stripe.PaymentIntent.create") as create:
            resp = self.client.post(reverse("create_payment_intent"), {}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(resp.data["code"], PRODUCT_UNAVAILABLE_CODE)
        create.assert_not_called()


class AdminConfigurationTests(OrderTypeTestCase):
    def test_choices_cover_every_requested_availability(self):
        self.assertEqual(
            [value for value, _label in AvailableFor.choices],
            ["all", "regular", "christmas", "new_year", "christmas_new_year"],
        )

    def test_availability_matrix(self):
        from api.services.holidays import product_available_for

        expected = {
            AvailableFor.ALL: (True, True, True),
            AvailableFor.REGULAR: (True, False, False),
            AvailableFor.CHRISTMAS: (False, True, False),
            AvailableFor.NEW_YEAR: (False, False, True),
            AvailableFor.CHRISTMAS_NEW_YEAR: (False, True, True),
        }
        for availability, (regular, christmas, new_year) in expected.items():
            product = Product(name="x", base_price=1, available_for=availability)
            self.assertEqual(product_available_for(product, None), regular)
            self.assertEqual(product_available_for(product, self.christmas), christmas)
            self.assertEqual(product_available_for(product, self.new_year), new_year)

    def test_a_future_event_with_the_same_theme_reuses_the_setting(self):
        next_year = HolidayEvent.objects.create(
            name="Christmas 2027", theme=HolidayEvent.Theme.CHRISTMAS, active=True
        )
        self.assertIn("Christmas Cake", self.list_names(next_year))


@override_settings(STORAGES=PLAIN_STATIC)
class AdminScreensTests(OrderTypeTestCase):
    """The order types are set on the card's page and in the product list."""

    def setUp(self):
        super().setUp()
        admin_user = get_user_model().objects.create_superuser(
            name="Card Admin", email="card-admin@example.com", password="pass"
        )
        self.client.force_login(admin_user)

    def test_card_editor_sets_the_order_types_of_each_version(self):
        data = {
            "name": "Festive Pelmeni",
            "categories": [str(self.shelf.id)],
            "filling_label": "Filling",
            "size_label": "Size",
            "description": "",
            "image_url": "",
            "promo_group": "",
            **management("products", 2),
            **version(0, filling="Beef", available_for="christmas_new_year"),
            **version(1, filling="Pork"),  # left at the default
        }
        resp = self.client.post("/admin/api/productfamily/add/", data)
        self.assertEqual(resp.status_code, 302, getattr(resp, "context_data", None))
        beef, pork = ProductFamily.objects.get(name="Festive Pelmeni").products.order_by(
            "filling"
        )
        self.assertEqual(beef.available_for, AvailableFor.CHRISTMAS_NEW_YEAR)
        self.assertEqual(pork.available_for, AvailableFor.REGULAR)

    def test_product_list_edits_and_filters_by_order_type(self):
        url = "/admin/api/product/"
        resp = self.client.get(url, {"available_for": "christmas"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            [p.pk for p in resp.context["cl"].result_list], [self.xmas_cake.pk]
        )
        self.assertContains(resp, "Christmas orders only")

    def test_product_form_offers_every_choice(self):
        resp = self.client.get(f"/admin/api/product/{self.pierogi.pk}/change/")
        self.assertEqual(resp.status_code, 200)
        for label in (
            "All orders (regular, Christmas and New Year)",
            "Regular orders only",
            "Christmas orders only",
            "New Year orders only",
            "Christmas and New Year orders only",
        ):
            self.assertContains(resp, label)


class RegularOnlyTests(OrderTypeTestCase):
    """``regular``: the everyday range only, never in a Christmas / New Year order."""

    def setUp(self):
        super().setUp()
        self.weekday = Product.objects.create(
            name="Weekday Soup",
            base_price=Decimal("6.00"),
            holiday_fee=Decimal("0"),
            available_for=AvailableFor.REGULAR,
        )
        self.weekday.categories.add(self.shelf)

    def test_listed_for_regular_orders_but_not_festive_ones(self):
        self.assertIn("Weekday Soup", self.list_names())
        self.assertNotIn("Weekday Soup", self.list_names(self.christmas))
        self.assertNotIn("Weekday Soup", self.list_names(self.new_year))

    def test_closed_event_still_counts_as_a_regular_order(self):
        self.christmas.active = False
        self.christmas.save()
        self.assertIn("Weekday Soup", self.list_names(self.christmas))

    def test_category_counts_include_it(self):
        resp = self.client.get(reverse("category-list"))
        shelf = next(row for row in resp.data if row["id"] == self.shelf.id)
        self.assertEqual(shelf["products_count"], 2)  # Everyday Dumplings + Weekday Soup

    def test_cannot_be_added_to_a_festive_cart(self):
        self.set_order_type(self.christmas)
        resp = self.add(self.weekday)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(resp.data["code"], PRODUCT_UNAVAILABLE_CODE)
        self.assertFalse(self.cart.items.filter(product=self.weekday).exists())

    def test_switching_to_christmas_asks_before_dropping_it(self):
        self.cart.items.create(product=self.weekday, quantity=1)
        resp = self.set_order_type(self.christmas)
        self.assertEqual(resp.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(resp.data["code"], UNAVAILABLE_ITEMS_CODE)
        self.assertEqual(
            [row["product_id"] for row in resp.data["unavailable_items"]],
            [self.weekday.id],
        )
        self.assertTrue(self.cart.items.filter(product=self.weekday).exists())

    def test_regular_checkout_sells_it(self):
        self.cart.items.create(product=self.weekday, quantity=2)
        resp = self.checkout()
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)
        self.assertEqual(Order.objects.get(pk=resp.data["id"]).items.get().product, self.weekday)

    def test_festive_checkout_refuses_it(self):
        self.set_order_type(self.christmas)
        self.cart.items.create(product=self.weekday, quantity=1)  # written behind the API
        resp = self.checkout()
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST, resp.data)
        self.assertFalse(Order.objects.exists())


def tearDownModule():
    cache.clear()
