"""
"Golden master" for catalogue behaviour: records everything that must NOT change when
products are regrouped into families / categories are reorganised, then compares.

    python manage.py snapshot_catalog_behaviour --out before.json
    ... change code / data ...
    python manage.py snapshot_catalog_behaviour --compare before.json

Read-only: nothing is written to the database. Baskets are defined by SKU id and
priced through the same services checkout uses (promo calculator, weight helper,
post-delivery rule), so a regression in money, weight, promo or delivery shows up as a
"money" difference. Names, category names and card counts are reported as "info"
differences — those change on purpose during the reorganisation.

Exit status 1 when any "money" difference is not covered by ``--allow``
(``sku:<id>:<field>`` or ``basket:<index>:<field>``).
"""

from __future__ import annotations

import json
from decimal import Decimal

from django.core.management.base import BaseCommand

from api.models import Order, OrderItem, Product, ProductCategory
from api.services.frozen_categories import product_has_frozen_category
from api.services.post_delivery_categories import product_has_post_delivery_category
from api.services.product_sales import SOLD_ORDER_STATUSES
from api.services.promotions import compute_promo, promo_definition_for_product

HOME_DELIVERY_FEE = Decimal("10")
FREE_HOME_DELIVERY_FROM = Decimal("200")
MIN_PARCEL_KG = Decimal("0.1")

# (label, [(sku id, quantity)]) — production ids; missing ids are reported and skipped.
BASKETS: list[tuple[str, list[tuple[int, int]]]] = [
    ("one jerky", [(70, 1)]),
    ("5 beef jerky", [(70, 5)]),
    ("6 beef jerky", [(70, 6)]),
    ("7 beef jerky", [(70, 7)]),
    ("12 beef jerky", [(70, 12)]),
    ("6 mixed jerky", [(70, 1), (203, 1), (71, 1), (272, 3)]),
    ("12 mixed jerky", [(70, 3), (203, 3), (71, 3), (272, 3)]),
    ("jerky + cutlets", [(70, 6), (53, 1)]),
    ("post only: jerky + pork fat", [(70, 2), (264, 1), (184, 1)]),
    ("post only: marinated", [(61, 2), (3, 1)]),
    ("post + courier", [(70, 6), (7, 2)]),
    ("frozen only", [(7, 2), (259, 1), (10, 3)]),
    ("frozen + ready pair", [(53, 1), (160, 1)]),
    ("ready only", [(153, 1), (157, 2)]),
    ("over £200", [(85, 3), (84, 3)]),
    ("two fillings same dish", [(259, 1), (51, 2), (7, 1)]),
    ("varenyky all fillings", [(10, 1), (2, 1), (16, 1), (11, 1), (14, 1), (15, 1), (55, 1)]),
    ("crepes frozen + ready", [(29, 1), (278, 1), (36, 2)]),
    ("cabbage rolls frozen + ready", [(17, 1), (295, 1), (21, 2), (143, 1)]),
    ("big mixed", [(70, 6), (259, 2), (53, 1), (160, 1), (153, 1), (85, 1)]),
    ("heavy (weight check)", [(95, 1), (249, 1)]),
    ("inactive sku", [(75, 1), (70, 1)]),
    ("empty", []),
]


def _d(value) -> str:
    return str(Decimal(str(value)).quantize(Decimal("0.01")))


def _category_names(product) -> list[str]:
    return sorted(c.name for c in product.categories.all())


class _Line:
    """Cart-like line for the promo calculator."""

    def __init__(self, product, quantity):
        self.product = product
        self.quantity = quantity
        self.item_price = None


class Command(BaseCommand):
    help = "Record / compare catalogue behaviour (read-only golden master)."

    def add_arguments(self, parser):
        parser.add_argument("--out", help="Write the snapshot to this JSON file.")
        parser.add_argument("--compare", help="Compare the current state with this JSON file.")
        parser.add_argument(
            "--allow",
            action="append",
            default=[],
            help="Allowed money difference, e.g. sku:95:weight (repeatable).",
        )

    def handle(self, *args, **options):
        current = self.build_snapshot()
        if options["out"]:
            with open(options["out"], "w", encoding="utf-8") as fh:
                json.dump(current, fh, indent=1, sort_keys=True, ensure_ascii=False)
            self.stdout.write(self.style.SUCCESS(f"Snapshot written to {options['out']}"))
        if options["compare"]:
            with open(options["compare"], encoding="utf-8") as fh:
                baseline = json.load(fh)
            bad = self.compare(baseline, current, set(options["allow"]))
            if bad:
                raise SystemExit(1)
        if not options["out"] and not options["compare"]:
            self.stdout.write(json.dumps(current, indent=1, sort_keys=True, ensure_ascii=False))

    # -- snapshot ---------------------------------------------------------------------

    def build_snapshot(self) -> dict:
        products = {
            p.id: p
            for p in Product.objects.prefetch_related("categories").order_by("id")
        }
        sku = {}
        for pid, p in products.items():
            promo = promo_definition_for_product(p)
            sku[str(pid)] = {
                # money — must never change
                "price": _d(p.price),
                "base_price": _d(p.base_price),
                "holiday_fee": _d(p.holiday_fee),
                "vat": bool(p.vat),
                "weight": _d(p.weight),
                "active": bool(p.active),
                "frozen": product_has_frozen_category(p),
                "ships_by_post": product_has_post_delivery_category(p),
                "promo": promo.group if promo else "",
                # info — changes on purpose
                "name": p.name,
                "categories": _category_names(p),
            }

        baskets = []
        for label, rows in BASKETS:
            lines, missing = [], []
            for pid, qty in rows:
                product = products.get(pid)
                if product is None:
                    missing.append(pid)
                    continue
                lines.append(_Line(product, qty))
            baskets.append(self._price_basket(label, lines, missing))

        sold = {
            str(pid): [int(p.sold_quantity or 0), int(p.sold_orders_count or 0)]
            for pid, p in products.items()
        }
        categories = {
            str(c.id): {
                "name": c.name,
                "sold_quantity": int(c.sold_quantity or 0),
                "products": c.products.filter(active=True).count(),
            }
            for c in ProductCategory.objects.order_by("id")
        }

        return {
            "sku": sku,
            "baskets": baskets,
            "sales": sold,
            "categories": categories,
            "kitchen_summary": self._kitchen_summary(),
            "order_names": self._order_names(),
        }

    def _price_basket(self, label, lines, missing) -> dict:
        subtotal = sum((l.product.price * l.quantity for l in lines), Decimal("0"))
        active_lines = [l for l in lines if l.product.active]
        promo = compute_promo(active_lines)
        weight = sum(
            (Decimal(str(l.product.weight)) * l.quantity for l in lines), Decimal("0")
        )
        all_post = bool(lines) and all(
            product_has_post_delivery_category(l.product) for l in lines
        )
        net = subtotal - promo.discount
        if not lines:
            fee = Decimal("0")
        elif all_post:
            fee = None  # quoted live by Sendcloud at checkout
        else:
            fee = Decimal("0") if subtotal >= FREE_HOME_DELIVERY_FROM else HOME_DELIVERY_FEE
        return {
            "label": label,
            "missing": missing,
            "subtotal": _d(subtotal),
            "promo_discount": _d(promo.discount),
            "promo_free_units": promo.free_units,
            "promo_eligible": promo.eligible_quantity,
            "promo_per_product": {
                str(k): _d(v) for k, v in sorted(promo.per_product_free.items())
            },
            "net": _d(net),
            "weight": _d(max(weight, MIN_PARCEL_KG) if lines else 0),
            "all_post": all_post,
            "home_fee": None if fee is None else _d(fee),
            "frozen_lines": sum(1 for l in lines if product_has_frozen_category(l.product)),
        }

    def _kitchen_summary(self) -> dict:
        from api.admin import OrderAdmin

        order_ids = list(
            Order.objects.filter(status__in=SOLD_ORDER_STATUSES)
            .order_by("-id")
            .values_list("id", flat=True)[:300]
        )
        admin = OrderAdmin(Order, None)
        frozen, ready, _ = admin._build_food_summary_rows(
            Order.objects.filter(pk__in=order_ids)
        )
        clean = lambda rows: sorted((n, q) for n, q in rows if n)  # noqa: E731
        return {
            "orders": len(order_ids),
            "frozen_total": sum(q for _, q in clean(frozen)),
            "ready_total": sum(q for _, q in clean(ready)),
            "frozen_lines": len(clean(frozen)),
            "ready_lines": len(clean(ready)),
            "frozen": clean(frozen),
            "ready": clean(ready),
        }

    def _order_names(self) -> dict:
        """Stored line names of 10 historic orders: must never be rewritten."""
        result = {}
        for order in Order.objects.filter(status__in=SOLD_ORDER_STATUSES).order_by("id")[:10]:
            result[str(order.id)] = [
                [i.item_name or "", _d(i.item_price) if i.item_price is not None else ""]
                for i in OrderItem.objects.filter(order=order).order_by("id")
            ]
        return result

    # -- compare ----------------------------------------------------------------------

    MONEY_SKU_FIELDS = (
        "price", "base_price", "holiday_fee", "vat", "weight", "active",
        "frozen", "ships_by_post", "promo",
    )
    MONEY_BASKET_FIELDS = (
        "subtotal", "promo_discount", "promo_free_units", "promo_eligible",
        "promo_per_product", "net", "weight", "all_post", "home_fee", "frozen_lines",
    )

    def compare(self, old: dict, new: dict, allow: set[str]) -> bool:
        money, info = [], []

        for pid, old_row in old["sku"].items():
            new_row = new["sku"].get(pid)
            if new_row is None:
                money.append((f"sku:{pid}:deleted", "SKU disappeared"))
                continue
            for field in self.MONEY_SKU_FIELDS:
                if old_row[field] != new_row[field]:
                    money.append(
                        (f"sku:{pid}:{field}", f"{old_row['name']!r}: {old_row[field]!r} -> {new_row[field]!r}")
                    )
            for field in ("name", "categories"):
                if old_row[field] != new_row[field]:
                    info.append(f"sku {pid} {field}: {old_row[field]!r} -> {new_row[field]!r}")
        for pid in set(new["sku"]) - set(old["sku"]):
            info.append(f"new sku {pid}: {new['sku'][pid]['name']!r}")

        for index, (a, b) in enumerate(zip(old["baskets"], new["baskets"])):
            for field in self.MONEY_BASKET_FIELDS:
                if a[field] != b[field]:
                    money.append((f"basket:{index}:{field}", f"{a['label']}: {a[field]!r} -> {b[field]!r}"))

        for key in ("kitchen_summary",):
            for field in ("orders", "frozen_total", "ready_total"):
                if old[key][field] != new[key][field]:
                    money.append((f"kitchen:{field}", f"{old[key][field]!r} -> {new[key][field]!r}"))
            if old[key]["frozen"] != new[key]["frozen"] or old[key]["ready"] != new[key]["ready"]:
                info.append("kitchen summary rows differ (names / split)")

        if old["sales"] != new["sales"]:
            money.append(("sales", "sold_quantity / sold_orders_count of some SKU changed"))
        if old["order_names"] != new["order_names"]:
            money.append(("order_names", "stored order line names/prices changed"))

        for cid, old_cat in old["categories"].items():
            new_cat = new["categories"].get(cid)
            if new_cat is None:
                info.append(f"category {cid} {old_cat['name']!r} removed")
            elif old_cat != new_cat:
                info.append(f"category {cid}: {old_cat} -> {new_cat}")
        for cid in set(new["categories"]) - set(old["categories"]):
            info.append(f"new category {cid} {new['categories'][cid]['name']!r}")

        unexpected = [(k, v) for k, v in money if k not in allow]
        allowed = [(k, v) for k, v in money if k in allow]

        self.stdout.write(self.style.MIGRATE_HEADING(f"Money / behaviour differences: {len(unexpected)}"))
        for key, text in unexpected:
            self.stdout.write(self.style.ERROR(f"  ! {key}: {text}"))
        if allowed:
            self.stdout.write(self.style.WARNING(f"Allowed differences: {len(allowed)}"))
            for key, text in allowed:
                self.stdout.write(f"  ~ {key}: {text}")
        self.stdout.write(self.style.MIGRATE_HEADING(f"Informational (names / categories / counts): {len(info)}"))
        for line in info[:80]:
            self.stdout.write(f"  - {line}")
        if len(info) > 80:
            self.stdout.write(f"  … and {len(info) - 80} more")
        if not unexpected:
            self.stdout.write(self.style.SUCCESS("No unexpected money/behaviour differences."))
        return bool(unexpected)
