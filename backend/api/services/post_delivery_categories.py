"""
Post-delivery (Royal Mail) eligibility.

Driven by ``Product.ships_by_post``. A basket qualifies for post delivery pricing only
when every line's product can be sent by post.
"""

from __future__ import annotations

from collections.abc import Iterable


def product_has_post_delivery_category(product) -> bool:
    """True when the product can be sent by post (kept for existing call sites)."""
    if not product:
        return False
    return bool(product.ships_by_post)


def all_products_have_post_delivery_category(products: Iterable) -> bool:
    """
    True when every non-null product in ``products`` can be sent by post.

    Empty iterables return False (same as legacy “no items → home delivery” paths).
    """
    products = [p for p in products if p]
    if not products:
        return False
    return all(product_has_post_delivery_category(p) for p in products)
