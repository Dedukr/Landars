"""
Product families — one storefront card for several SKUs (fillings, sizes, frozen / ready).

Each SKU stays its own ``Product``; a family only groups them. This module holds every
family-aware query so views/serializers never re-derive the rules:

* which SKU represents a family in a card listing (:func:`representative_queryset`),
* which choices the card offers (:func:`build_options_map`),
* keeping SKU categories in step with the family (:func:`sync_family_categories`),
* family-level sales totals (:func:`rebuild_family_sales_counters`).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

from django.db.models import (
    Case,
    Count,
    F,
    IntegerField,
    Prefetch,
    Q,
    QuerySet,
    Sum,
    Value,
    When,
    Window,
)
from django.db.models.functions import RowNumber

from localization.content import storage_label, tr

DESCRIPTION_PREVIEW_CHARS = 240


# --- query helpers -----------------------------------------------------------------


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


# A card: a family's range of one storage type, ``(family_id, storage)``.
Card = tuple[int, str]


def size_only_cards() -> set[Card]:
    """
    Cards whose active versions differ only by size (one filling, two or more sizes),
    e.g. a salad sold as 500 g and 1 kg. The shop shows each of these as one card with a
    size picker; every other version is a card of its own.
    """
    from api.models import Product

    rows = (
        Product.objects.filter(active=True, family__isnull=False)
        .values("family_id", "storage")
        .annotate(
            fillings=Count("filling", distinct=True),
            sizes=Count("size", distinct=True),
        )
        .filter(fillings=1, sizes__gte=2)
    )
    return {(r["family_id"], r["storage"]) for r in rows}


def shop_card_key(
    product_id: int, family_id: int | None, storage: str, size_cards: set[Card]
) -> tuple:
    """
    The shop card a product is shown on (see ``collapse_variants=size``): the sizes of a
    size-only dish share one card; every other product is a card of its own. Counts on
    category tiles use this so they match what the listing shows.
    """
    if family_id and (family_id, storage) in size_cards:
        return ("f", family_id, storage)
    return ("p", product_id)


def representative_queryset(products: QuerySet, cards: set[Card] | None = None) -> QuerySet:
    """
    One SKU per card within ``products`` (already filtered by the caller).

    A card is a family's fresh or frozen range (so a dish sold both ways shows as
    two cards), or a standalone product on its own. The representative is the SKU the
    customer sees first: the family's ``default_product`` when it passed the filters and
    has that storage, otherwise the best seller, lowest id last. Because filters run
    first, a "Frozen" filter or a search for "lamb" naturally yields the frozen / lamb
    SKU as the representative.

    ``cards`` limits collapsing to those ``(family_id, storage)`` cards; every other
    product then stays a card of its own.
    """
    from api.models import Product

    if cards is None:
        card_key = Case(
            When(family_id__isnull=True, then=-F("id")),
            default=F("family_id"),
            output_field=IntegerField(),
        )
    else:
        if not cards:
            return Product.objects.filter(pk__in=products.values("pk"))
        on_a_card = Q()
        for family_id, storage in cards:
            on_a_card |= Q(family_id=family_id, storage=storage)
        card_key = Case(
            When(on_a_card, then=F("family_id")),
            default=-F("id"),
            output_field=IntegerField(),
        )
    rank = Window(
        expression=RowNumber(),
        partition_by=[card_key, F("storage")],
        order_by=[
            Case(
                When(pk=F("family__default_product_id"), then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            ).asc(),
            F("sold_quantity").desc(),
            Case(
                When(storage="ready", then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            ).asc(),
            F("id").asc(),
        ],
    )
    ranked = products.order_by().annotate(_card_rank=rank).filter(_card_rank=1)
    return Product.objects.filter(pk__in=ranked.values("pk"))


def search_filter(term: str) -> Q:
    """
    Match for one search term (case-insensitive, partial): the product's name, its card's
    name, its filling, its storage ("frozen" / "ready") or any shelf it sits on.

    Shelves are matched through a subquery on the join table so a product on several
    shelves is still one row (no ``distinct()``, which the card window query can't take).
    """
    from api.models import Product

    # Every language is searched whatever the page's language: a Russian speaker on the
    # English page who types "пельмени" still finds the dumplings.
    match = Q()
    for suffix in ("", "_ru", "_uk"):
        match |= (
            Q(**{f"name{suffix}__icontains": term})
            | Q(**{f"family__name{suffix}__icontains": term})
            | Q(**{f"filling{suffix}__icontains": term})
            | Q(
                pk__in=Product.categories.through.objects.filter(
                    **{f"productcategory__name{suffix}__icontains": term}
                ).values("product_id")
            )
        )
    # "frozen" / "fresh" (the labels) and "ready" (the stored value) match by storage.
    word = term.strip().lower()
    by_word = {v: v for v in Product.Storage.values}
    by_word.update({label.lower(): value for value, label in Product.Storage.choices})
    for language in ("ru", "uk"):
        by_word.update(
            {storage_label(value, language).lower(): value for value in Product.Storage.values}
        )
    if word in by_word:
        match |= Q(storage=by_word[word])
    return match


def search_relevance(terms: list[str]):
    """
    Ordering key for a search: ``0`` when every term is found in the product's own name
    or its card's name (the dish itself), ``1`` when some term only matched a filling,
    storage or shelf.
    """
    name_match = Q()
    for term in terms:
        term_match = Q()
        for suffix in ("", "_ru", "_uk"):
            term_match |= Q(**{f"name{suffix}__icontains": term}) | Q(
                **{f"family__name{suffix}__icontains": term}
            )
        name_match &= term_match
    return Case(
        When(name_match, then=Value(0)),
        default=Value(1),
        output_field=IntegerField(),
    )


def family_ids_for(product_ids: Iterable[int]) -> set[int]:
    """Every product id in the families of ``product_ids`` (the ids themselves included)."""
    from api.models import Product

    ids = {int(i) for i in product_ids}
    if not ids:
        return set()
    families = set(
        Product.objects.filter(pk__in=ids, family__isnull=False).values_list(
            "family_id", flat=True
        )
    )
    siblings = set(
        Product.objects.filter(family_id__in=families).values_list("id", flat=True)
    )
    return ids | siblings


# --- options (what a card offers) -----------------------------------------------------


def _preview(text: str | None) -> str:
    text = (text or "").strip()
    if len(text) <= DESCRIPTION_PREVIEW_CHARS:
        return text
    return text[: DESCRIPTION_PREVIEW_CHARS - 1].rstrip() + "…"


def _option_sort_key(entry: dict) -> tuple:
    # Ordered by the English source, so a card lists its versions in the same order in
    # every language.
    return (
        entry["_sort"][0].lower(),
        entry["_sort"][1].lower(),
        0 if entry["storage"] == "ready" else 1,
        entry["id"],
    )


# ``build_options_map`` default: offer every active SKU, whatever the order type.
ANY_ORDER_TYPE = object()


def build_options_map(
    products: Iterable,
    event=ANY_ORDER_TYPE,
    same_storage: bool = False,
    cards: set[Card] | None = None,
) -> dict[int, dict]:
    """
    ``{product_id: {"family": {...}, "options": [...]}}`` for every product in
    ``products`` whose family has at least two **active** SKUs. Other products (single,
    standalone) are absent, so they render as ordinary products. Constant queries.

    ``event`` (an open holiday event, or None for a regular order) keeps only the SKUs
    that can be ordered for that order type, so a card never offers a version the
    customer can't buy. Left out, every SKU is offered and each carries its
    ``available_for`` so the client can tell.

    ``same_storage`` (shop listings, where ready and frozen are separate cards) offers
    only the versions with the product's own storage; the product page offers them all.

    ``cards`` (with ``same_storage``) offers versions only on those ``(family_id, storage)``
    cards; other products get no options.
    """
    from api.models import Product, ProductFamily, ProductImage

    products = [p for p in products if p.id]
    family_ids = {p.family_id for p in products if p.family_id}
    if not family_ids:
        return {}

    members = (
        Product.objects.filter(family_id__in=family_ids, active=True)
        .prefetch_related(
            Prefetch(
                "images",
                queryset=ProductImage.objects.order_by("sort_order", "created_at"),
            ),
        )
        .order_by("id")
    )
    if event is not ANY_ORDER_TYPE:
        from api.services.holidays import filter_available_for

        members = filter_available_for(members, event)

    by_family: dict[int, list[dict]] = defaultdict(list)
    for member in members:
        images = list(member.images.all())
        by_family[member.family_id].append(
            {
                "id": member.id,
                "slug": member.slug,
                "name": tr(member, "name"),
                "filling": tr(member, "filling"),
                "size": tr(member, "size"),
                "storage": member.storage,
                "storage_label": storage_label(member.storage),
                "price": str(member.price),
                "description": _preview(tr(member, "description")),
                "_sort": (member.filling, member.size),
                "primary_image": images[0].image_url if images else None,
                "promo_group": member.promo_group,
                "ships_by_post": member.ships_by_post,
                "available_for": member.available_for,
            }
        )

    families = {
        f.id: f
        for f in ProductFamily.objects.filter(
            id__in=[fid for fid, rows in by_family.items() if len(rows) >= 2]
        )
    }

    result: dict[int, dict] = {}
    for product in products:
        family = families.get(product.family_id)
        if family is None:
            continue
        options = by_family[family.id]
        if same_storage:
            if cards is not None and (family.id, product.storage) not in cards:
                continue
            options = [o for o in options if o["storage"] == product.storage]
            if len(options) < 2:
                continue
        result[product.id] = {
            "family": {
                "id": family.id,
                "name": tr(family, "name"),
                "filling_label": tr(family, "filling_label"),
                "size_label": tr(family, "size_label"),
                "fallback_image": family.image_url or None,
            },
            "options": [
                {k: v for k, v in o.items() if k != "_sort"}
                for o in sorted(options, key=_option_sort_key)
            ],
        }
    return result


def options_for_product(product) -> dict:
    """``build_options_map`` for one product (``{}`` when it has no options)."""
    return build_options_map([product]).get(product.id, {})


# --- categories ------------------------------------------------------------------------


def family_category_ids(family, storage: str) -> set[int]:
    """
    The shelves a product of ``family`` with this ``storage`` belongs on.

    Normally the card's own categories; frozen versions go to ``family.frozen_categories``
    instead when the card sets them (fresh cutlets on Main Dishes, frozen ones on the
    Marinated Meat shelf, one product page for both).
    """
    if storage == "frozen":
        frozen = set(family.frozen_categories.values_list("id", flat=True))
        if frozen:
            return frozen
    return set(family.categories.values_list("id", flat=True))


def sync_family_categories(family, adopt: bool = False) -> int:
    """
    Make every SKU in ``family`` carry exactly the family's categories.

    A family without categories leaves its SKUs alone, unless ``adopt`` is set: then it
    takes the union of its SKUs' categories first (used when a card is created from
    existing products, so creating a card never strips categories). Returns SKUs changed.
    """
    wanted = set(family.categories.values_list("id", flat=True))
    products = list(family.products.all())
    if not wanted:
        if not adopt:
            return 0
        for product in products:
            wanted |= set(product.categories.values_list("id", flat=True))
        if not wanted:
            return 0
        family.categories.set(wanted)
    changed = 0
    for product in products:
        product_wanted = family_category_ids(family, product.storage)
        if set(product.categories.values_list("id", flat=True)) != product_wanted:
            product._syncing_categories = True
            try:
                product.categories.set(product_wanted)
            finally:
                product._syncing_categories = False
            changed += 1
    return changed


def sync_product_categories(product) -> bool:
    """Reset a family SKU's categories to its family's. True when something changed."""
    if not product.family_id:
        return False
    if not product.family.categories.exists():
        return False
    wanted = family_category_ids(product.family, product.storage)
    if set(product.categories.values_list("id", flat=True)) == wanted:
        return False
    product._syncing_categories = True
    try:
        product.categories.set(wanted)
    finally:
        product._syncing_categories = False
    return True


# --- promotion ---------------------------------------------------------------------------


def sync_family_promo(family) -> int:
    """Copy the card's promo group to every SKU in it. Returns SKUs changed."""
    return family.products.exclude(promo_group=family.promo_group).update(
        promo_group=family.promo_group
    )


def sync_product_promo(product) -> bool:
    """A family SKU always carries its card's promo group. True when it changed."""
    if not product.family_id:
        return False
    wanted = product.family.promo_group
    if product.promo_group == wanted:
        return False
    product.promo_group = wanted
    type(product).objects.filter(pk=product.pk).update(promo_group=wanted)
    return True


# --- sales ------------------------------------------------------------------------------


def rebuild_family_sales_counters(family_ids: Iterable[int]) -> None:
    """
    Family ``sold_quantity`` = sum of its SKUs; ``sold_orders_count`` = distinct sold
    orders containing any of its SKUs (an order with two fillings counts once).
    """
    from api.models import OrderItem, ProductFamily
    from api.services.product_sales import SOLD_ORDER_STATUSES

    ids = sorted({int(f) for f in family_ids if f is not None})
    if not ids:
        return
    rows = (
        OrderItem.objects.filter(
            product__family_id__in=ids, order__status__in=SOLD_ORDER_STATUSES
        )
        .values("product__family_id")
        .annotate(qty=Sum("quantity"), orders=Count("order_id", distinct=True))
    )
    agg = {
        row["product__family_id"]: (
            max(0, int(row["qty"] or 0)),
            int(row["orders"] or 0),
        )
        for row in rows
    }
    for fid in ids:
        qty, orders = agg.get(fid, (0, 0))
        ProductFamily.objects.filter(pk=fid).update(
            sold_quantity=qty, sold_orders_count=orders
        )


def family_ids_for_products(product_ids: Iterable[int]) -> list[int]:
    from api.models import Product

    ids = [int(p) for p in product_ids if p is not None]
    if not ids:
        return []
    return list(
        Product.objects.filter(pk__in=ids, family__isnull=False)
        .values_list("family_id", flat=True)
        .distinct()
    )
