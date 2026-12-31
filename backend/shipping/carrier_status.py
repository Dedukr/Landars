"""
Turn Sendcloud's free-text carrier status ("In transit", "Out for delivery today")
into one of a few stable codes.

The codes let the storefront show the status in the customer's language; the carrier
text itself is always English. Pure function: no logging, no database.
"""

from __future__ import annotations

PENDING_SHIPMENT = "pending_shipment"
LABEL_CREATED = "label_created"
IN_TRANSIT = "in_transit"
OUT_FOR_DELIVERY = "out_for_delivery"
DELIVERED = "delivered"
SHIPMENT_FAILED = "shipment_failed"

CARRIER_STATUS_CODES = (
    PENDING_SHIPMENT,
    LABEL_CREATED,
    IN_TRANSIT,
    OUT_FOR_DELIVERY,
    DELIVERED,
    SHIPMENT_FAILED,
)

# Exact (lower-cased) messages first; then the same keys are tried as substrings,
# in this order.
_MESSAGE_CODES: dict[str, str] = {
    "no label": PENDING_SHIPMENT,
    "ready to send": LABEL_CREATED,
    "ready to process": PENDING_SHIPMENT,
    "being announced": LABEL_CREATED,
    "announcing": LABEL_CREATED,
    "in transit": IN_TRANSIT,
    "on the way": IN_TRANSIT,
    "in transportation": IN_TRANSIT,
    "picked up": IN_TRANSIT,
    "collected": IN_TRANSIT,
    "departed": IN_TRANSIT,
    "arrived": IN_TRANSIT,
    "out for delivery": OUT_FOR_DELIVERY,
    "on route": OUT_FOR_DELIVERY,
    "out for delivery today": OUT_FOR_DELIVERY,
    "delivered": DELIVERED,
    "successfully delivered": DELIVERED,
    "failed": SHIPMENT_FAILED,
    "returned": SHIPMENT_FAILED,
    "address invalid": SHIPMENT_FAILED,
    "undeliverable": SHIPMENT_FAILED,
}

# Sendcloud status ids used when the message says nothing we know.
_STATUS_ID_CODES: dict[int, str] = {
    999: PENDING_SHIPMENT,
    1000: LABEL_CREATED,
}


def carrier_status_code(
    message: str | None, status_id: int | None = None
) -> str | None:
    """The stable code for a Sendcloud carrier status, or None when it is unknown."""
    if not message:
        return None
    lowered = message.strip().lower()
    if lowered in _MESSAGE_CODES:
        return _MESSAGE_CODES[lowered]
    for key, code in _MESSAGE_CODES.items():
        if key in lowered:
            return code
    if status_id is not None:
        return _STATUS_ID_CODES.get(status_id)
    return None
