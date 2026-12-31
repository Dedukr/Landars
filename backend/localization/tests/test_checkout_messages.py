"""Checkout errors reach the customer whole and in the page's language.

The catalogues may still be empty (they are filled by ``translate_po``), so these tests
check the plumbing: the message is built while the request's language is active, it is
the message alone (no English prefix around it), and internals never leak.
"""

from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils.translation import get_language
from rest_framework import status
from rest_framework.test import APIClient

from api.checkout_security import money_to_pence
from api.models import Cart, Order, Product
from account.models import Profile

User = get_user_model()


def tagged(message):
    """Stand-in for gettext: shows which language was active when the text was built."""
    return f"[{get_language()}] {message}"


class CheckoutMessageTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            email="checkout-lang@example.com",
            password="SecurePass123!",
            first_name="Olena",
            surname="Buyer",
            is_email_verified=True,
        )
        self.client.force_authenticate(self.user)
        product = Product.objects.create(
            name="Varenyky", base_price=Decimal("10.00"), holiday_fee=Decimal("0"), active=True
        )
        self.cart = Cart.objects.create(user=self.user, is_home_delivery=False)
        self.cart.items.create(product=product, quantity=1)

    def checkout(self, language, **extra):
        payload = {
            "first_name": "Olena",
            "surname": "Buyer",
            "phone": "+447700900123",
            "shipping_method_id": 8,
            "address": {
                "address_line": "1 High Street",
                "address_line2": "",
                "city": "London",
                "postal_code": "SW1A 1AA",
                "country": "GB",
            },
            "bill_use_delivery_address": True,
        }
        payload.update(extra)
        with patch(
            "api.checkout_security.resolve_post_delivery_fee", return_value=Decimal("0.00")
        ):
            return self.client.post(
                reverse("order-list"), payload, format="json", HTTP_X_SITE_LANGUAGE=language
            )

    @patch("account.order_phone.gettext", side_effect=tagged)
    def test_a_missing_phone_is_reported_in_the_page_language_with_its_field(self, _):
        Profile.objects.filter(user=self.user).update(phone="")
        resp = self.checkout("ua", phone="")

        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(resp.data["field"], "phone")
        self.assertEqual(resp.data["error"], "[uk] Phone number is required to place an order")

    @patch("api.checkout_security.gettext", side_effect=tagged)
    @patch("api.checkout_security.stripe.PaymentIntent.retrieve")
    def test_a_payment_that_does_not_match_shows_only_the_translated_reason(self, retrieve, _):
        retrieve.return_value = MagicMock(
            status="succeeded",
            amount=money_to_pence(Decimal("99.00")),
            currency="gbp",
            metadata={"user_id": str(self.user.id)},
        )
        resp = self.checkout("ru", payment_intent_id="pi_wrong_amount")

        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(resp.data["error"], "[ru] Payment amount does not match order total")
        self.assertFalse(Order.objects.exists())

    def test_an_unexpected_failure_shows_a_generic_message_and_logs_the_details(self):
        with patch(
            "api.views.OrderItem.objects.create",
            side_effect=RuntimeError("connection to db-internal:5432 refused"),
        ), self.assertLogs("api.views", level="ERROR") as logs:
            resp = self.checkout("en")

        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertNotIn("db-internal", resp.data["error"])
        self.assertIn("could not create your order", resp.data["error"])
        self.assertIn("db-internal", "\n".join(logs.output))
        self.assertFalse(Order.objects.exists())
