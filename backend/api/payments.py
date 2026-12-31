"""
Stripe payment processing views
"""

import json
import logging
from decimal import Decimal

import stripe
from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST
from django.utils.translation import gettext
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.checkout_security import money_to_pence
from api.models import Cart

logger = logging.getLogger(__name__)

# Configure Stripe
stripe.api_key = settings.STRIPE_SECRET_KEY


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def create_payment_intent(request):
    """
    Create a Stripe Payment Intent for the authenticated user's current cart.

    Amount is computed server-side from the cart (never from the client body).
    """
    try:
        try:
            cart = Cart.objects.prefetch_related("items__product").get(
                user=request.user
            )
        except Cart.DoesNotExist:
            return Response(
                {"error": gettext("Cart not found")}, status=status.HTTP_404_NOT_FOUND
            )

        # A switched-off product is never sold. Its line is dropped and the customer
        # reviews the basket again: the total they saw is no longer the total.
        from api.views import CartView

        if CartView.drop_inactive_lines(cart):
            return Response(Cart.ITEMS_REMOVED_ERROR, status=status.HTTP_409_CONFLICT)

        if not cart.items.exists():
            return Response(
                {"error": gettext("Cart is empty")}, status=status.HTTP_400_BAD_REQUEST
            )

        # Never take payment for a basket that checkout will refuse.
        from api.services.holidays import cart_unavailable_items, order_type_error_body

        unavailable = cart_unavailable_items(cart)
        if unavailable:
            return Response(
                order_type_error_body(unavailable, cart.holiday_event),
                status=status.HTTP_400_BAD_REQUEST,
            )

        total = Decimal(str(cart.total_price or 0))
        amount_pence = money_to_pence(total)
        if amount_pence <= 0:
            return Response(
                {"error": gettext("Invalid cart total")}, status=status.HTTP_400_BAD_REQUEST
            )

        currency = "gbp"
        # Ignore client amount/currency; only allow opaque metadata keys we control.
        payment_intent = stripe.PaymentIntent.create(
            amount=amount_pence,
            currency=currency,
            metadata={
                "user_id": str(request.user.id),
                "user_email": request.user.email or "",
                "cart_id": str(cart.id),
                "expected_amount_pence": str(amount_pence),
            },
            automatic_payment_methods={
                "enabled": True,
            },
        )

        logger.info(
            "Payment intent created: %s for user=%s amount_pence=%s",
            payment_intent.id,
            request.user.email,
            amount_pence,
        )

        return Response(
            {
                "client_secret": payment_intent.client_secret,
                "payment_intent_id": payment_intent.id,
                "amount": amount_pence,
                "currency": currency,
            },
            status=status.HTTP_201_CREATED,
        )

    except stripe.error.StripeError as e:
        logger.error(f"Stripe error creating payment intent: {str(e)}")
        return Response(
            {"error": gettext("We could not start the payment. Please try again.")},
            status=status.HTTP_400_BAD_REQUEST,
        )
    except Exception as e:
        logger.error(f"Error creating payment intent: {str(e)}")
        return Response(
            {"error": gettext("Internal server error")},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )


@csrf_exempt
@require_POST
def stripe_webhook(request):
    """
    Handle Stripe webhook events
    """
    payload = request.body
    sig_header = request.META.get("HTTP_STRIPE_SIGNATURE")
    endpoint_secret = settings.STRIPE_WEBHOOK_SECRET

    try:
        event = stripe.Webhook.construct_event(payload, sig_header, endpoint_secret)
    except ValueError as e:
        logger.error(f"Invalid payload: {str(e)}")
        return HttpResponse(status=400)
    except stripe.SignatureVerificationError as e:
        logger.error(f"Invalid signature: {str(e)}")
        return HttpResponse(status=400)

    event_type = event["type"]
    data_object = event["data"]["object"]

    # Invoice Pay by Bank Checkout Sessions (authoritative payment confirmation).
    if event_type in (
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
    ):
        from billing.services.invoice_payment import (
            InvoicePaymentError,
            get_invoice_payment_service,
        )

        try:
            metadata = (data_object.get("metadata") or {}) if isinstance(
                data_object, dict
            ) else {}
            if metadata.get("purpose") == "invoice_pay_by_bank" or metadata.get(
                "invoice_id"
            ):
                # async_payment_succeeded / completed with payment_status=paid
                get_invoice_payment_service().reconcile_checkout_session(
                    data_object, require_paid=True
                )
        except InvoicePaymentError as exc:
            logger.error("Invoice checkout reconciliation rejected: %s", exc)
            # Return 200 so Stripe does not retry forever on validation rejects
            # (amount/currency mismatch). Ops can investigate from logs.
        except Exception:
            logger.exception("Error reconciling invoice Checkout Session webhook")
            return HttpResponse(status=500)
        return HttpResponse(status=200)

    if event_type == "checkout.session.async_payment_failed":
        logger.error(
            "Invoice Checkout async payment failed: %s",
            data_object.get("id") if isinstance(data_object, dict) else data_object,
        )
        return HttpResponse(status=200)

    # Handle the event
    if event_type == "payment_intent.succeeded":
        payment_intent = data_object
        payment_intent_id = payment_intent["id"]
        logger.info(f"Payment succeeded: {payment_intent_id}")

        # Invoice Pay by Bank may also surface as payment_intent.succeeded.
        pi_meta = payment_intent.get("metadata") or {}
        if pi_meta.get("purpose") == "invoice_pay_by_bank" and pi_meta.get(
            "invoice_id"
        ):
            try:
                from billing.services.invoice_payment import get_invoice_payment_service

                # Reconstruct a session-like payload from the PaymentIntent.
                session_like = {
                    "id": "",
                    "metadata": pi_meta,
                    "payment_status": "paid",
                    "status": "complete",
                    "currency": payment_intent.get("currency"),
                    "amount_total": payment_intent.get("amount"),
                    "payment_intent": payment_intent_id,
                }
                get_invoice_payment_service().reconcile_checkout_session(
                    session_like, require_paid=True
                )
            except Exception:
                logger.exception(
                    "Error reconciling invoice PaymentIntent %s", payment_intent_id
                )
            return HttpResponse(status=200)

        # Find order with this payment intent ID
        from shipping.sendcloud_shipping import ShippingService

        from .models import Order

        try:
            order = Order.objects.get(payment_intent_id=payment_intent_id)

            from api.services.product_sales import set_order_status

            if order.status != "paid":
                set_order_status(order, "paid", payment_status="succeeded")
                logger.info(f"Updated order {order.id} status to paid")
            elif order.payment_status != "succeeded":
                order.payment_status = "succeeded"
                order.save(update_fields=["payment_status"])

            # Home delivery: legacy Sendcloud path when checkout selected a method
            details = getattr(order, "shipping_details", None)
            if details and details.shipping_method_id and order.is_home_delivery:
                try:
                    shipping_service = ShippingService()
                    result = shipping_service.create_shipment_for_order(order)

                    if result.get("skipped"):
                        logger.info(
                            "Order %s: legacy shipment skipped (post-delivery uses shipping app)",
                            order.id,
                        )
                    elif result.get("success"):
                        logger.info(
                            f"Shipment created via webhook for order {order.id}: "
                            f"tracking={result.get('tracking_number')}"
                        )
                    else:
                        logger.warning(
                            f"Failed to create shipment via webhook for order {order.id}: "
                            f"{result.get('error')}"
                        )
                except Exception as e:
                    logger.error(
                        f"Exception while creating shipment via webhook for order {order.id}: {e}",
                        exc_info=True,
                    )
            elif order.is_home_delivery:
                logger.info(
                    "Order %s: home delivery without shipping method id; no legacy parcel",
                    order.id,
                )

            # Do not auto-promote paid → ready_to_ship.
            # If ops sets status to ready_to_ship manually, shipment automation
            # remains automatic via shipping signals on that transition.

        except Order.DoesNotExist:
            logger.warning(
                f"No order found with payment_intent_id: {payment_intent_id}"
            )
        except Exception as e:
            logger.error(
                f"Error processing payment_intent.succeeded webhook: {e}", exc_info=True
            )

    elif event_type == "payment_intent.payment_failed":
        payment_intent = data_object
        logger.error(f"Payment failed: {payment_intent['id']}")

        # Handle failed payment
        # Update order status to failed

    elif event_type == "payment_intent.canceled":
        payment_intent = data_object
        logger.info(f"Payment canceled: {payment_intent['id']}")

        # Handle canceled payment

    else:
        logger.info(f"Unhandled event type: {event_type}")

    return HttpResponse(status=200)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_payment_intent_status(request, payment_intent_id):
    """
    Get the status of a payment intent owned by the current user.
    """
    try:
        payment_intent = stripe.PaymentIntent.retrieve(payment_intent_id)
        metadata = getattr(payment_intent, "metadata", None) or {}
        if str(metadata.get("user_id") or "") != str(request.user.id):
            return Response(
                {"error": gettext("Payment not found")}, status=status.HTTP_404_NOT_FOUND
            )

        return Response(
            {
                "id": payment_intent.id,
                "status": payment_intent.status,
                "amount": payment_intent.amount,
                "currency": payment_intent.currency,
                "created": payment_intent.created,
            }
        )

    except stripe.error.StripeError as e:
        logger.error(f"Stripe error retrieving payment intent: {str(e)}")
        return Response(
            {"error": gettext("We could not check the payment. Please try again.")},
            status=status.HTTP_400_BAD_REQUEST,
        )
    except Exception as e:
        logger.error(f"Error retrieving payment intent: {str(e)}")
        return Response(
            {"error": gettext("Internal server error")},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def create_customer(request):
    """
    Create a Stripe customer for the user
    """
    try:
        customer = stripe.Customer.create(
            email=request.user.email,
            name=request.user.name,
            metadata={
                "user_id": str(request.user.id),
            },
        )

        # Store customer ID in user profile if needed
        # You might want to add a stripe_customer_id field to your user model

        return Response(
            {
                "customer_id": customer.id,
            },
            status=status.HTTP_201_CREATED,
        )

    except stripe.error.StripeError as e:
        logger.error(f"Stripe error creating customer: {str(e)}")
        return Response(
            {"error": gettext("We could not set up the payment. Please try again.")},
            status=status.HTTP_400_BAD_REQUEST,
        )
    except Exception as e:
        logger.error(f"Error creating customer: {str(e)}")
        return Response(
            {"error": gettext("Internal server error")},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
