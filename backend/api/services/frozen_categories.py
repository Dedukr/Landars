"""
Frozen-product detection.

Driven by ``Product.storage`` (``"frozen"`` / ``"ready"``). Category groups no longer
decide what is frozen — they are storefront navigation only.
"""

from __future__ import annotations


def product_has_frozen_category(product) -> bool:
    """True when the product is sold frozen (kept for existing call sites)."""
    if not product:
        return False
    from api.models import Product

    return product.storage == Product.Storage.FROZEN
