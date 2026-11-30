"""
2026-11 catalogue reorganisation: shelves (categories), sections (navigation groups),
product names and product families (one card per dish with fillings / sizes / frozen /
ready-to-eat). The data plans live in ``api/catalog_reorg_plan.py`` (shelves, sections,
names) and ``api/catalog_families.py`` (families).

Dry run by default — everything runs inside a transaction that is rolled back, so the
printed report is exactly what ``--apply`` would do. Idempotent: re-running after a
successful ``--apply`` changes nothing.

Run AFTER migrations 0063-0065 (``Product.storage`` and ``promo_group`` must be filled in).

    python manage.py reorganize_catalog                  # preview
    python manage.py reorganize_catalog --apply          # do it (take a DB backup first)
    python manage.py reorganize_catalog --undo-families --apply   # ungroup all cards
"""

from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from api import catalog_families as families_plan
from api import catalog_reorg_plan as plan
from api.models import CategoryGroup, Product, ProductCategory, ProductFamily


def clean_product_name(name: str) -> str:
    """Strip "Frozen" / "Chilled" (and "Prepared") prefixes, tidy whitespace and case."""
    cleaned = re.sub(r"\s+", " ", name).strip()
    lowered = cleaned.lower()
    for prefix in plan.NAME_PREFIXES_TO_STRIP:
        if lowered.startswith(prefix):
            cleaned = cleaned[len(prefix):].strip()
            break
    if cleaned and cleaned[0].islower():
        cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned or name


class Command(BaseCommand):
    help = "Reorganise categories, groups, product names and product families (cards)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Write the changes. Without it the command only prints a preview.",
        )
        parser.add_argument(
            "--undo-families",
            action="store_true",
            help="Ungroup every card (products keep their names, prices and history).",
        )

    def handle(self, *args, **options):
        apply = options["apply"]
        self.changes = 0
        self.warnings: list[str] = []

        with transaction.atomic():
            if options["undo_families"]:
                self._undo_families()
            else:
                self._apply_data_fixes()
                self._clean_product_names()
                self._build_families()
                self._place_on_shelves()
                self._rebuild_family_sales()
                self._rebuild_groups()
            self._report()
            if not apply:
                transaction.set_rollback(True)

        if apply:
            from api.signals import (
                invalidate_category_list_caches,
                invalidate_product_list_caches,
            )

            invalidate_category_list_caches()
            invalidate_product_list_caches()

        self.stdout.write("")
        if self.warnings:
            self.stdout.write(self.style.WARNING(f"{len(self.warnings)} warning(s):"))
            for warning in self.warnings:
                self.stdout.write(self.style.WARNING(f"  ! {warning}"))
        verb = "Applied" if apply else "Would apply"
        self.stdout.write(self.style.SUCCESS(f"{verb} {self.changes} change(s)."))
        if not apply:
            self.stdout.write("Dry run — nothing was saved. Re-run with --apply.")

    # -- helpers -----------------------------------------------------------------------

    def _say(self, text: str) -> None:
        self.stdout.write(text)

    def _change(self, text: str) -> None:
        self.changes += 1
        self.stdout.write(f"  * {text}")

    def _warn(self, text: str) -> None:
        self.warnings.append(text)

    def _section(self, title: str) -> None:
        self.stdout.write("")
        self.stdout.write(self.style.MIGRATE_HEADING(title))

    # -- shelves -----------------------------------------------------------------------

    def _ensure_shelves(self) -> dict[str, ProductCategory]:
        """Create / rename the shelf categories. Returns shelf key -> category."""
        self._section("Shelves")
        shelves: dict[str, ProductCategory] = {}
        for key, (category_id, name, old_names) in plan.SHELVES.items():
            category = None
            if category_id is not None:
                category = ProductCategory.objects.filter(pk=category_id).first()
                if category is None:
                    self._warn(f"Shelf {name!r}: category #{category_id} is missing.")
            if category is None:
                category = ProductCategory.objects.filter(name=name).first()
            if category is None:
                category = ProductCategory.objects.create(name=name)
                self._change(f"Shelf {name!r} created (#{category.id})")
            elif category.name != name:
                if category.name not in old_names:
                    self._warn(
                        f"Category #{category.id} is {category.name!r}, expected one of "
                        f"{(name, *old_names)!r} — renamed anyway."
                    )
                old = category.name
                category.name = name
                category.save(update_fields=["name"])
                self._change(f"Shelf #{category.id}: {old!r} -> {name!r}")
            else:
                self._say(f"  = shelf #{category.id} {name!r}")
            shelves[key] = category
        return shelves

    def _place_on_shelves(self) -> None:
        """Every card / product sits on exactly its shelf (plus EXTRA_SHELVES)."""
        from api.services.product_families import sync_family_categories

        shelves = self._ensure_shelves()
        self._section("Place cards on shelves")
        shelf_ids = {c.id for c in shelves.values()}
        placed = 0

        for spec in families_plan.FAMILIES:
            family = ProductFamily.objects.filter(name=spec.name).first()
            if family is None:
                continue
            keys = (spec.shelf, *plan.EXTRA_SHELVES.get(spec.key, ()))
            wanted = {shelves[k].id for k in keys}
            if set(family.categories.values_list("id", flat=True)) != wanted:
                family.categories.set(wanted)
                placed += 1
                self._change(f"Card {family.name!r} -> " + ", ".join(plan.SHELVES[k][1] for k in keys))
            sync_family_categories(family)

        by_old_id = {old: shelves[shelf].id for old, shelf in plan.CATEGORY_TO_SHELF.items()}
        for product in Product.objects.filter(family__isnull=True).order_by("id"):
            current = set(product.categories.values_list("id", flat=True))
            shelf = plan.SOLO_SHELVES.get(product.id)
            if shelf is not None:
                wanted = {shelves[shelf].id}
            else:
                mapped = {by_old_id[c] for c in current if c in by_old_id}
                if len(mapped) != 1:
                    if current and current <= shelf_ids and len(current) == 1:
                        continue  # already on a shelf from an earlier run
                    self._warn(
                        f"#{product.id} {product.name!r} has no single shelf "
                        f"(categories {sorted(current)}) — add it to SOLO_SHELVES."
                    )
                    continue
                wanted = mapped
            if current != wanted:
                product.categories.set(wanted)
                placed += 1
                self._change(f"#{product.id} {product.name!r} -> shelf(s) {sorted(wanted)}")
        if not placed:
            self._say("  = every card is already on its shelf")

        self._retire_old_categories(shelf_ids)

        from api.services.product_sales import rebuild_category_sales_counters

        rebuild_category_sales_counters(ProductCategory.objects.values_list("id", flat=True))

    def _retire_old_categories(self, shelf_ids: set[int]) -> None:
        self._section("Retire merged categories")
        for old_id in sorted(plan.CATEGORY_TO_SHELF):
            if old_id in shelf_ids:
                continue
            category = ProductCategory.objects.filter(pk=old_id).first()
            if category is None:
                self._say(f"  = #{old_id} already gone")
                continue
            leftover = category.products.count()
            if leftover:
                self._warn(f"Category #{old_id} {category.name!r} still has {leftover} product(s) — kept.")
                continue
            name = category.name
            category.delete()
            self._change(
                f"Category #{old_id} {name!r} deleted "
                f"(old links go to #{plan.CATEGORY_MERGES.get(old_id)})"
            )

    # -- products ----------------------------------------------------------------------

    def _clean_product_names(self) -> None:
        self._section("Product names (drop Frozen / Chilled — shown as a badge instead)")
        for product in Product.objects.order_by("id"):
            new_name = clean_product_name(product.name)
            if new_name != product.name:
                old = product.name
                product.name = new_name
                product.save(update_fields=["name"])
                self._change(f"#{product.id} [{product.storage}]: {old!r} → {new_name!r}")

    def _apply_data_fixes(self) -> None:
        self._section("Data fixes")
        for product_id, kg in families_plan.WEIGHT_FIXES.items():
            product = Product.objects.filter(pk=product_id).first()
            if product is None:
                self._warn(f"Weight fix: product #{product_id} missing.")
                continue
            new_weight = Decimal(kg)
            if product.weight == new_weight:
                self._say(f"  = #{product_id} weight already {kg} kg")
            elif product.weight > 50:
                old = product.weight
                product.weight = new_weight
                product.save(update_fields=["weight"])
                self._change(f"#{product_id} {product.name!r}: weight {old} kg → {kg} kg (grams typed as kg)")
            else:
                self._warn(f"#{product_id} weight is {product.weight} kg, expected a wrong value — left alone.")

    def _build_families(self) -> None:
        self._section("Product families (one card per dish)")
        for spec in families_plan.FAMILIES:
            rows = []
            problems = []
            seen_combos = set()
            for product_id, filling, size in spec.skus:
                product = Product.objects.filter(pk=product_id).first()
                if product is None:
                    problems.append(f"product #{product_id} missing")
                    continue
                combo = (filling, size, product.storage)
                if combo in seen_combos:
                    problems.append(
                        f"#{product_id} duplicates {filling!r}/{size!r}/{product.storage}"
                    )
                    continue
                seen_combos.add(combo)
                other = product.family
                if other is not None and other.name != spec.name:
                    problems.append(f"#{product_id} already on card {other.name!r}")
                    continue
                rows.append((product, filling, size))
            if problems:
                self._warn(f"Card {spec.name!r}: " + "; ".join(problems))
            if len(rows) < 2:
                self._warn(f"Card {spec.name!r}: fewer than two usable products — skipped.")
                continue

            family = ProductFamily.objects.filter(name=spec.name).first()
            notes = []
            if family is None:
                family = ProductFamily.objects.create(
                    name=spec.name,
                    filling_label=spec.filling_label,
                    size_label=spec.size_label,
                )
                notes.append("created")
            else:
                for attr, value in (
                    ("filling_label", spec.filling_label),
                    ("size_label", spec.size_label),
                ):
                    if getattr(family, attr) != value:
                        setattr(family, attr, value)
                        family.save(update_fields=[attr])
                        notes.append(f"{attr} = {value!r}")

            # Twins (same filling + size, frozen and ready) share one name; the best
            # seller's name wins (frozen on a tie) so cards, kitchen and orders agree.
            twins: dict[tuple[str, str], list[Product]] = {}
            for product, filling, size in rows:
                twins.setdefault((filling, size), []).append(product)

            if family.promo_group != spec.promo:
                family.promo_group = spec.promo
                family.save(update_fields=["promo_group"])
                notes.append(f"promo = {spec.promo or 'none'}")

            linked = 0
            for product, filling, size in rows:
                changed = []
                if product.family_id != family.id:
                    product.family = family
                    changed.append("family")
                if product.filling != filling:
                    product.filling = filling
                    changed.append("filling")
                if product.size != size:
                    product.size = size
                    changed.append("size")
                group = twins[(filling, size)]
                if len(group) > 1:
                    best = max(
                        group,
                        key=lambda p: (p.sold_quantity or 0, p.storage == "frozen"),
                    )
                    if product.name != best.name:
                        product.name = best.name
                        changed.append("name")
                if changed:
                    product.save(update_fields=changed)
                    linked += 1
            if linked:
                notes.append(f"{linked} product(s) linked")

            active = sum(1 for p, _, _ in rows if p.active)
            if notes:
                self._change(
                    f"Card {spec.name!r}: {len(rows)} products ({active} active); "
                    + ", ".join(notes)
                )
            else:
                self._say(f"  = card {spec.name!r} up to date ({len(rows)} products)")

    def _rebuild_family_sales(self) -> None:
        from api.services.product_families import rebuild_family_sales_counters

        rebuild_family_sales_counters(ProductFamily.objects.values_list("id", flat=True))

    def _undo_families(self) -> None:
        self._section("Ungroup all cards")
        linked = Product.objects.filter(family__isnull=False).count()
        if linked:
            Product.objects.filter(family__isnull=False).update(family=None, filling="", size="")
            self._change(f"{linked} product(s) detached from their cards")
        removed = ProductFamily.objects.count()
        if removed:
            ProductFamily.objects.all().delete()
            self._change(f"{removed} card(s) deleted")

    # -- groups ------------------------------------------------------------------------

    def _rebuild_groups(self) -> None:
        self._section("Category groups")
        frozen_group_id = plan.LEGACY_FROZEN_GROUP_ID
        post_group_id = plan.LEGACY_POST_GROUP_ID
        reserved = {frozen_group_id, post_group_id}
        shelf_ids = {
            key: ProductCategory.objects.filter(name=name).values_list("id", flat=True).first()
            for key, (_cid, name, _old) in plan.SHELVES.items()
        }
        kept_ids = set()

        for entry in plan.NAVIGATION_GROUPS:
            group = None
            if entry["id"] is not None and entry["id"] not in reserved:
                group = CategoryGroup.objects.filter(pk=entry["id"]).first()
            if group is None:
                for name in (entry["name"], *entry["aliases"]):
                    group = CategoryGroup.objects.filter(name=name).first()
                    if group is not None:
                        break
            created = False
            if group is None:
                group = CategoryGroup.objects.create(name=entry["name"])
                created = True
            kept_ids.add(group.id)

            wanted = [shelf_ids[key] for key in entry["categories"] if shelf_ids.get(key)]
            for key in entry["categories"]:
                if not shelf_ids.get(key):
                    self._warn(f"Group {entry['name']!r}: shelf {key!r} does not exist.")
            current = set(group.categories.values_list("id", flat=True))
            notes = []
            if created:
                notes.append("created")
            if group.name != entry["name"]:
                notes.append(f"renamed from {group.name!r}")
                group.name = entry["name"]
            if group.storage_filter:
                notes.append("storage filter cleared")
                group.storage_filter = ""
            if current != set(wanted):
                added = sorted(set(wanted) - current)
                removed = sorted(current - set(wanted))
                if added:
                    notes.append(f"+{added}")
                if removed:
                    notes.append(f"-{removed}")
                group.categories.set(wanted)
            if notes:
                group.save()
                self._change(f"Group #{group.id} {group.name!r}: " + ", ".join(notes))
            else:
                self._say(f"  = group {group.name!r} up to date")

        # Legacy "Frozen products" group → "Frozen" shortcut tile (keeps its image).
        frozen_tile = CategoryGroup.objects.filter(pk=frozen_group_id).first()
        if frozen_tile is None:
            frozen_tile = CategoryGroup.objects.filter(storage_filter="frozen").first()
        if frozen_tile is None:
            frozen_tile = CategoryGroup.objects.create(
                name=plan.FROZEN_TILE_NAME, storage_filter="frozen"
            )
            self._change(f"Group #{frozen_tile.id} {plan.FROZEN_TILE_NAME!r} created as frozen tile")
        else:
            notes = []
            if frozen_tile.name != plan.FROZEN_TILE_NAME:
                notes.append(f"renamed from {frozen_tile.name!r}")
                frozen_tile.name = plan.FROZEN_TILE_NAME
            if frozen_tile.storage_filter != "frozen":
                notes.append("now lists all frozen products")
                frozen_tile.storage_filter = "frozen"
            if frozen_tile.categories.exists():
                notes.append("child categories cleared")
                frozen_tile.categories.clear()
            if notes:
                frozen_tile.save()
                self._change(f"Group #{frozen_tile.id} {frozen_tile.name!r}: " + ", ".join(notes))
            else:
                self._say(f"  = frozen tile #{frozen_tile.id} up to date")
        kept_ids.add(frozen_tile.id)

        # "Delivery by post" shortcut tiles (``ships_by_post``) are part of the storefront.
        kept_ids.update(
            CategoryGroup.objects.filter(ships_by_post=True).values_list("id", flat=True)
        )

        # Legacy "Delivery by post" group → removed (Product.ships_by_post replaces it).
        post_group = CategoryGroup.objects.filter(pk=post_group_id).first()
        if post_group is not None and post_group.id not in kept_ids:
            if "post" in post_group.name.lower():
                name = post_group.name
                post_group.delete()
                self._change(f"Group #{post_group_id} {name!r} deleted (replaced by 'Ships by post')")
            else:
                self._warn(
                    f"Group #{post_group_id} is {post_group.name!r}, not the post group — not deleted."
                )

        for group in CategoryGroup.objects.exclude(pk__in=kept_ids):
            self._warn(f"Group #{group.id} {group.name!r} is not in the plan — left unchanged.")

    # -- report ------------------------------------------------------------------------

    def _report(self) -> None:
        self._section("Result")
        grouped = set(
            CategoryGroup.objects.filter(storage_filter="").values_list(
                "categories__id", flat=True
            )
        )
        for category in ProductCategory.objects.order_by("name"):
            count = category.products.filter(active=True).count()
            flag = "" if category.id in grouped else "   <- not in any group"
            self._say(f"  {category.name:<32} #{category.id:<4} {count:>3} active{flag}")
            if category.id not in grouped:
                self._warn(f"Category {category.name!r} (#{category.id}) is not in any navigation group.")

        storage = Counter(
            Product.objects.filter(active=True).values_list("storage", flat=True)
        )
        post = Product.objects.filter(active=True, ships_by_post=True).count()
        cards = {
            ("f", fid) if fid else ("p", pid)
            for pid, fid in Product.objects.filter(active=True).values_list("id", "family_id")
        }
        self._say(
            f"  Active products: {storage.get('frozen', 0)} frozen, "
            f"{storage.get('ready', 0)} ready to eat, {post} ship by post; "
            f"{len(cards)} storefront cards, {ProductFamily.objects.count()} families."
        )

        names = Counter(
            (p.name.lower(), p.storage)
            for p in Product.objects.filter(active=True).only("name", "storage")
        )
        for (name, storage_value), n in names.items():
            if n > 1:
                self._warn(f"{n} active {storage_value} products named {name!r}.")
