"""
Read-only integrity audit of products, product families (cards) and categories.

    python manage.py check_catalog_integrity            # exit 1 on errors
    python manage.py check_catalog_integrity --strict   # warnings fail too

Run after every deploy / data change. Rules (E = error, W = warning):

 C1  E  every product on a card has exactly the card's categories (frozen ones: its frozen shelves, if set)
 C2  E  no two products on a card share (filling, size, storage)
 C3  W  card with fewer than two products
 C4  W  ambiguous card: several products of one storage type with an empty filling
 C5  E  default product belongs to its card
 C6  W  active card whose products are all inactive (hidden from the shop)
 C7  W  active product without any photo (and no fallback photo on its card)
 C8  E  weight not in (0, 50] kg
 C9  W  products on one card disagree on "ships by post"
 C10 E  card sales totals differ from the sum of its products
 C11 E  a product on a card has a different promo group than its card
 C12 W  two active products would show the same name on an order line
 C13 W  active product named "Jerky" without the Jerky 5+1 promo group
 C14 W  card on several shelves (allowed only for plan.EXTRA_SHELVES)
 C15 E  shelf (category) that is not in exactly one section (navigation group)
 C16 W  shelf with fewer than plan.MIN_CARDS_PER_SHELF active products (shop cards)
 C17 E  active product without any shelf
"""

from __future__ import annotations

from collections import Counter, defaultdict

from django.core.management.base import BaseCommand
from django.db.models import Count, Sum

from api import catalog_families as families_plan
from api import catalog_reorg_plan as plan
from api.models import CategoryGroup, OrderItem, Product, ProductCategory, ProductFamily
from api.services.product_sales import SOLD_ORDER_STATUSES
from api.services.promotions import JERKY_5_1


class Command(BaseCommand):
    help = "Audit products / families / categories for inconsistencies (read-only)."

    def add_arguments(self, parser):
        parser.add_argument("--strict", action="store_true", help="Treat warnings as failures.")

    def handle(self, *args, **options):
        self.errors: list[str] = []
        self.warnings: list[str] = []

        families = list(
            ProductFamily.objects.prefetch_related(
                "categories", "frozen_categories", "products__categories"
            )
        )
        for family in families:
            self.check_family(family)

        self.check_products()
        self.check_shelves(families)
        self.check_family_sales(families)
        self.check_display_names()

        for line in self.errors:
            self.stdout.write(self.style.ERROR(f"ERROR   {line}"))
        for line in self.warnings:
            self.stdout.write(self.style.WARNING(f"WARNING {line}"))
        summary = (
            f"{len(families)} families, {Product.objects.count()} products: "
            f"{len(self.errors)} error(s), {len(self.warnings)} warning(s)."
        )
        if self.errors or (options["strict"] and self.warnings):
            self.stdout.write(self.style.ERROR(summary))
            raise SystemExit(1)
        self.stdout.write(self.style.SUCCESS(summary))

    def err(self, code, text):
        self.errors.append(f"{code} {text}")

    def warn(self, code, text):
        self.warnings.append(f"{code} {text}")

    # -- families -----------------------------------------------------------------------

    def check_family(self, family):
        products = list(family.products.all())
        label = f"card {family.name!r} (#{family.id})"
        wanted = {c.id for c in family.categories.all()}

        if len(products) < 2:
            self.warn("C3", f"{label} has {len(products)} product(s).")

        combos = Counter((p.filling, p.size, p.storage) for p in products)
        for combo, n in combos.items():
            if n > 1:
                self.err("C2", f"{label}: {n} products share filling/size/storage {combo}.")

        per_storage = Counter(p.storage for p in products if not p.filling and not p.size)
        for storage, n in per_storage.items():
            if n > 1:
                self.warn("C4", f"{label}: {n} {storage} products have an empty filling.")

        if family.default_product_id and family.default_product_id not in {p.id for p in products}:
            self.err("C5", f"{label}: default product #{family.default_product_id} is not on this card.")

        if products and not any(p.active for p in products):
            self.warn("C6", f"{label}: every product is inactive, the card is hidden.")

        frozen_wanted = {c.id for c in family.frozen_categories.all()} or wanted
        for product in products:
            have = {c.id for c in product.categories.all()}
            expected = frozen_wanted if product.storage == "frozen" else wanted
            if wanted and have != expected:
                self.err(
                    "C1",
                    f"{label}: product #{product.id} {product.name!r} has categories "
                    f"{sorted(have)}, card has {sorted(expected)} for {product.storage} versions.",
                )

        if len({p.ships_by_post for p in products}) > 1:
            self.warn("C9", f"{label}: products disagree on 'ships by post'.")

        for product in products:
            if product.promo_group != family.promo_group:
                self.err(
                    "C11",
                    f"{label}: product #{product.id} {product.name!r} has promo "
                    f"{product.promo_group or 'none'!r}, card has {family.promo_group or 'none'!r}.",
                )

        allowed = 1 + len(
            plan.EXTRA_SHELVES.get(
                next((s.key for s in families_plan.FAMILIES if s.name == family.name), ""), ()
            )
        )
        if len(wanted) > allowed:
            self.warn("C14", f"{label} is on {len(wanted)} shelves.")

    # -- products -------------------------------------------------------------------------

    def check_products(self):
        products = Product.objects.select_related("family").prefetch_related("images", "categories")
        for product in products:
            if not (0 < product.weight <= 50):
                self.err("C8", f"product #{product.id} {product.name!r}: weight {product.weight} kg.")
            if product.active and not product.images.all():
                fallback = product.family.image_url if product.family_id else None
                if not fallback:
                    self.warn("C7", f"product #{product.id} {product.name!r} has no photo.")
            if (
                product.active
                and "jerky" in product.name.lower()
                and product.promo_group != JERKY_5_1.group
            ):
                self.warn("C13", f"product #{product.id} {product.name!r} is not on the Jerky 5+1 promo.")
            if product.active and not product.categories.all():
                self.err("C17", f"product #{product.id} {product.name!r} is on no shelf.")

    def check_shelves(self, families):
        sections = defaultdict(list)
        for group in CategoryGroup.objects.filter(storage_filter="").prefetch_related("categories"):
            for category in group.categories.all():
                sections[category.id].append(group.name)

        # The shop shows every active product (each version of a dish) as its own card.
        cards = defaultdict(set)
        for product in Product.objects.filter(active=True).prefetch_related("categories"):
            for category in product.categories.all():
                cards[category.id].add(product.id)

        for category in ProductCategory.objects.order_by("name"):
            groups = sections.get(category.id, [])
            if len(groups) != 1:
                self.err(
                    "C15",
                    f"shelf {category.name!r} (#{category.id}) is in {len(groups)} sections {groups}.",
                )
            count = len(cards.get(category.id, ()))
            if count < plan.MIN_CARDS_PER_SHELF:
                self.warn(
                    "C16",
                    f"shelf {category.name!r} (#{category.id}) has {count} card(s), "
                    f"fewer than {plan.MIN_CARDS_PER_SHELF}.",
                )

    def check_family_sales(self, families):
        rows = (
            OrderItem.objects.filter(
                product__family__isnull=False, order__status__in=SOLD_ORDER_STATUSES
            )
            .values("product__family_id")
            .annotate(qty=Sum("quantity"), orders=Count("order_id", distinct=True))
        )
        expected = {r["product__family_id"]: (int(r["qty"] or 0), r["orders"]) for r in rows}
        for family in families:
            qty, orders = expected.get(family.id, (0, 0))
            if (family.sold_quantity, family.sold_orders_count) != (qty, orders):
                self.err(
                    "C10",
                    f"card {family.name!r}: stored sales "
                    f"({family.sold_quantity}, {family.sold_orders_count}) != ({qty}, {orders}).",
                )

    def check_display_names(self):
        seen = defaultdict(list)
        for product in Product.objects.filter(active=True).select_related("family"):
            seen[product.display_name].append(product.id)
        for name, ids in seen.items():
            if len(ids) > 1:
                self.warn("C12", f"display name {name!r} is shared by products {ids}.")
