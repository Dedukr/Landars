"""
Frozen / ready-to-eat product families ("variants").

Each version of a dish stays its own ``Product`` (own price, weight, stock of orders,
sales stats). Versions are linked by ``Product.variant_of`` → the family's main product.
The storefront shows one card per family with a Frozen / Ready to eat switch.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

from django.db.models import Q, QuerySet


def parse_storage_param(raw: str | None) -> list[str]:
    """``"frozen,ready"`` → ``["frozen", "ready"]``; unknown values are dropped."""
    from api.models import Product

    if not raw:
        return []
    valid = set(Product.Storage.values)
    seen: list[str] = []
    for part in raw.split(","):
        value = part.strip().lower()
        if value in valid and value not in seen:
            seen.append(value)
    return seen


def collapse_variant_families(products: QuerySet) -> QuerySet:
    """
    Keep one product per family within ``products``.

    A variant is hidden when its main product is also in the (already filtered)
    queryset; otherwise the variant itself stands in for the family — e.g. when the
    main product is inactive, or a "Frozen" filter matches only the frozen version.
    """
    return products.exclude(variant_of__in=products.values("pk"))


def family_ids_for(product_ids: Iterable[int]) -> set[int]:
    """Every product id in the families of ``product_ids`` (the ids themselves included)."""
    from api.models import Product

    ids = {int(i) for i in product_ids}
    if not ids:
        return set()
    roots = {
        root or pid
        for pid, root in Product.objects.filter(pk__in=ids).values_list("id", "variant_of_id")
    }
    family = set(
        Product.objects.filter(Q(pk__in=roots) | Q(variant_of_id__in=roots)).values_list(
            "id", flat=True
        )
    )
    return ids | family


def _variant_entry(product) -> dict:
    return {
        "id": product.id,
        "storage": product.storage,
        "storage_label": product.get_storage_display(),
        "price": str(product.price),
    }


def _sort_key(entry: dict) -> tuple:
    # Ready to eat first, then frozen; stable by id.
    return (0 if entry["storage"] == "ready" else 1, entry["id"])


def build_variant_map(products: Iterable) -> dict[int, list[dict]]:
    """
    ``{product_id: [variant entries]}`` for every product in ``products`` that belongs to
    a family with at least two active versions. One query for the whole page.
    """
    from api.models import Product

    products = list(products)
    root_ids = {p.variant_of_id or p.id for p in products if p.id}
    if not root_ids:
        return {}

    members = Product.objects.filter(
        Q(pk__in=root_ids) | Q(variant_of_id__in=root_ids), active=True
    ).only("id", "storage", "variant_of_id", "base_price", "holiday_fee")

    families: dict[int, list[dict]] = defaultdict(list)
    for member in members:
        families[member.variant_of_id or member.id].append(_variant_entry(member))

    result: dict[int, list[dict]] = {}
    for product in products:
        family = families.get(product.variant_of_id or product.id, [])
        if len(family) >= 2:
            result[product.id] = sorted(family, key=_sort_key)
    return result


def variants_for_product(product) -> list[dict]:
    """Variant entries for a single product (detail view)."""
    return build_variant_map([product]).get(product.id, [])
