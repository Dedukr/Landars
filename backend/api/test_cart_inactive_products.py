"""
A product switched off in the admin (``active=False``) after it went into a basket.

The storefront can't load it, so the cart page used to drop it silently while the header
badge still counted it, and a "sent by post" one kept the basket a parcel, so the
Christmas / New Year order type was refused. The server now removes such lines itself.
"""

from decimal import Decimal
from unittest.mock import patch

from django.urls import reverse
from rest_framework import status

from api.models import Order, Product
from api.test_holiday_orders import POST_CHECK, HolidayTestCase


def sent_by_post(name):
    """POST_CHECK stand-in: only the product called ``name`` ships by post."""
    return lambda product: bool(product) and product.name == name


class CartDropsInactiveProductsTests(HolidayTestCase):
    def setUp(self):
        super().setUp()
        self.hidden = Product.objects.create(
            name="Sausage",
            base_price=Decimal("8.00"),
            holiday_fee=Decimal("0"),
            available_for=Product.AvailableFor.ALL,
        )
        self.cart.items.create(product=self.pierogi, quantity=2)
        self.cart.items.create(product=self.hidden, quantity=1)
        Product.objects.filter(pk=self.hidden.pk).update(active=False)

    def test_reading_the_cart_drops_the_line(self):
        resp = self.client.get(reverse("cart"))
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual([i["product"] for i in resp.data["items"]], [self.pierogi.id])
        self.assertFalse(self.cart.items.filter(product=self.hidden).exists())

    def test_hidden_parcel_line_no_longer_blocks_a_holiday_order(self):
        self.cart.is_home_delivery = False  # what the hidden "sent by post" line caused
        self.cart.save()
        with patch(POST_CHECK, side_effect=sent_by_post("Sausage")):
            resp = self.put_cart({"holiday_event": self.christmas.id})
        self.assertEqual(resp.status_code, status.HTTP_200_OK, resp.data)
        self.cart.refresh_from_db()
        self.assertTrue(self.cart.is_home_delivery)
        self.assertEqual(self.cart.holiday_event, self.christmas)

    def test_checkout_refuses_and_drops_the_line_instead_of_selling_it(self):
        resp = self.checkout()
        self.assertEqual(resp.status_code, status.HTTP_409_CONFLICT, resp.data)
        self.assertEqual(resp.data["code"], "cart_items_removed")
        self.assertFalse(Order.objects.exists())
        self.assertEqual(
            list(self.cart.items.values_list("product_id", flat=True)), [self.pierogi.id]
        )

    def test_checkout_and_payment_also_redo_the_delivery_type(self):
        # Only the hidden "Sausage" ships by post, so it alone made the basket a parcel.
        for attempt in ("checkout", "payment"):
            with self.subTest(attempt):
                if attempt == "payment":
                    self.cart.items.create(product=self.hidden, quantity=1)
                self.cart.is_home_delivery = False
                self.cart.save()
                with patch(POST_CHECK, side_effect=sent_by_post("Sausage")), patch(
                    "api.payments.stripe.PaymentIntent.create"
                ) as create:
                    if attempt == "checkout":
                        resp = self.checkout()
                    else:
                        resp = self.client.post(
                            reverse("create_payment_intent"), {}, format="json"
                        )
                self.assertEqual(resp.status_code, status.HTTP_409_CONFLICT, resp.data)
                create.assert_not_called()
                self.cart.refresh_from_db()
                self.assertTrue(self.cart.is_home_delivery)  # no longer a parcel

    def test_payment_redoes_the_fee_without_the_dropped_lines(self):
        # 20.00 of pierogi + 200.00 of the hidden product: free delivery (>= 200) only
        # while the hidden line counts. Payment loads the cart with prefetched items.
        self.cart.items.filter(product=self.hidden).update(quantity=25)
        self.cart.delivery_fee = Decimal("0")
        self.cart.save()
        with patch("api.payments.stripe.PaymentIntent.create") as create:
            resp = self.client.post(reverse("create_payment_intent"), {}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_409_CONFLICT, resp.data)
        create.assert_not_called()
        self.cart.refresh_from_db()
        self.assertTrue(self.cart.is_home_delivery)
        self.assertEqual(self.cart.delivery_fee, Decimal("10"))
