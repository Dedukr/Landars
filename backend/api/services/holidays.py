"""Holiday (Christmas / New Year) website orders.

Customers choose an occasion, never a day. A holiday cart pays the event's
``surcharge_percent`` on its items subtotal; the rate is frozen into
``Order.holiday_fee`` at checkout. Holiday orders are home-delivery only —
parcel (post) carts can't be holiday orders.
"""

from __future__ import annotations

from typing import Any

from django.core.cache import cache
from django.utils.translation import gettext, gettext_lazy

HOLIDAY_EVENTS_CACHE_KEY = "api:holiday_events:open:v1"
HOLIDAY_EVENTS_CACHE_SECONDS = 300

UNAVAILABLE_CODE = "holiday_unavailable"
# A product can't be ordered for the cart's order type (regular / Christmas / New Year).
PRODUCT_UNAVAILABLE_CODE = "product_unavailable_for_order_type"
# Switching order type would drop products; the client must confirm first (HTTP 409).
UNAVAILABLE_ITEMS_CODE = "order_type_has_unavailable_items"
POST_DELIVERY_MESSAGE = gettext_lazy(
    "Holiday delivery isn't available for parcel (post) orders."
)


def open_holiday_events():
    """Events customers can choose right now."""
    from api.models import HolidayEvent

    return list(HolidayEvent.objects.filter(active=True).order_by("theme", "id"))


def serialize_holiday_event(event) -> dict[str, Any] | None:
    if event is None:
        return None
    from localization.content import tr

    name = tr(event, "name")
    return {
        "id": event.id,
        "name": name,
        "theme": event.theme,
        "emoji": event.emoji,
        "label": f"{event.emoji} {name}".strip(),
        "surcharge_percent": str(event.surcharge_percent),
        "delivery_window_label": tr(event, "delivery_window_label"),
    }


def open_holiday_events_payload() -> list[dict[str, Any]]:
    """Cached public list used by ``GET /api/holiday-events/``."""
    from api.cache_utils import localized_key

    key = localized_key(HOLIDAY_EVENTS_CACHE_KEY)
    data = cache.get(key)
    if data is None:
        data = [serialize_holiday_event(e) for e in open_holiday_events()]
        cache.set(key, data, HOLIDAY_EVENTS_CACHE_SECONDS)
    return data


def invalidate_holiday_events_cache() -> None:
    from api.cache_utils import localized_keys

    cache.delete_many([HOLIDAY_EVENTS_CACHE_KEY, *localized_keys(HOLIDAY_EVENTS_CACHE_KEY)])
    # Which festive products a listing shows depends on which events are open.
    from api.cache_utils import bump_products_cache_generation

    bump_products_cache_generation()


def holiday_choice_error(event, cart) -> str | None:
    """Why ``cart`` can't be a holiday order for ``event`` (None when it can)."""
    if event is None or not event.is_open():
        if event is None:
            return gettext("Holiday orders are closed. Please choose regular delivery.")
        return gettext("%(holiday)s orders are closed. Please choose regular delivery.") % {
            "holiday": _event_name(event)
        }
    if not cart.is_home_delivery:
        return str(POST_DELIVERY_MESSAGE)
    return None


def _event_name(event) -> str:
    from localization.content import tr

    return tr(event, "name")


def _product_name(product) -> str:
    return product.localized_display_name()


# --- product availability by order type --------------------------------------------------
#
# The order type is the cart's holiday event (None = regular order). ``Product.available_for``
# is matched against the event's ``theme``, never against a date, so the same setting works
# for every future Christmas / New Year event. An event that is switched off behaves like a
# regular order: nothing festive can be ordered for it.


def order_event(event):
    """The event that decides product availability: an open event, else None (regular)."""
    return event if event is not None and event.is_open() else None


def availability_values_for(event) -> list[str]:
    """``Product.available_for`` values that can be ordered for ``event`` (None = regular)."""
    from api.models import HolidayEvent, Product

    values = [Product.AvailableFor.ALL]
    theme = getattr(order_event(event), "theme", None)
    if theme is None:
        values.append(Product.AvailableFor.REGULAR)
    elif theme == HolidayEvent.Theme.CHRISTMAS:
        values += [Product.AvailableFor.CHRISTMAS, Product.AvailableFor.CHRISTMAS_NEW_YEAR]
    elif theme == HolidayEvent.Theme.NEW_YEAR:
        values += [Product.AvailableFor.NEW_YEAR, Product.AvailableFor.CHRISTMAS_NEW_YEAR]
    return [str(v) for v in values]


def product_available_for(product, event) -> bool:
    return product.available_for in availability_values_for(event)


def filter_available_for(queryset, event):
    """Products of ``queryset`` that can be ordered for ``event`` (None = regular)."""
    return queryset.filter(available_for__in=availability_values_for(event))


def open_event_by_id(raw_id) -> Any:
    """The open holiday event with this id, or None (missing, malformed or switched off)."""
    from api.models import HolidayEvent

    try:
        pk = int(raw_id)
    except (TypeError, ValueError):
        return None
    return HolidayEvent.objects.filter(pk=pk, active=True).first()


def unavailable_cart_items(items, event) -> list:
    """Cart (or order) lines whose product can't be ordered for ``event``."""
    allowed = set(availability_values_for(event))
    return [item for item in items if item.product.available_for not in allowed]


def unavailable_items_payload(items) -> list[dict[str, Any]]:
    return [
        {
            "product_id": item.product_id,
            "name": _product_name(item.product),
            "quantity": str(item.quantity),
            "available_for": item.product.available_for,
        }
        for item in items
    ]


def unavailable_items_message(items, event) -> str:
    names = ", ".join(_product_name(item.product) for item in items)
    event = order_event(event)
    if event is None:
        return gettext("Not available for regular orders: %(products)s.") % {"products": names}
    return gettext("Not available for %(holiday)s orders: %(products)s.") % {
        "holiday": _event_name(event),
        "products": names,
    }


def cart_unavailable_items(cart) -> list:
    return unavailable_cart_items(
        cart.items.select_related("product"), cart.holiday_event
    )


def order_type_error_body(items, event, code: str = PRODUCT_UNAVAILABLE_CODE) -> dict[str, Any]:
    """JSON body for "these lines can't be ordered for this order type"."""
    return {
        "error": unavailable_items_message(items, event),
        "code": code,
        "unavailable_items": unavailable_items_payload(items),
    }


def single_product_error_body(product, event) -> dict[str, Any]:
    event = order_event(event)
    if event is None:
        message = gettext("%(product)s isn't available for regular orders.") % {
            "product": _product_name(product)
        }
    else:
        message = gettext("%(product)s isn't available for %(holiday)s orders.") % {
            "product": _product_name(product),
            "holiday": _event_name(event),
        }
    return {
        "error": message,
        "code": PRODUCT_UNAVAILABLE_CODE,
        "unavailable_items": [
            {
                "product_id": product.id,
                "name": _product_name(product),
                "available_for": product.available_for,
            }
        ],
    }
