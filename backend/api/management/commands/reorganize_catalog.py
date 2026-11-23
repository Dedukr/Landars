"""
2026-11 catalogue reorganisation: clean categories, navigation groups, product names and
frozen / ready-to-eat variant families. The data plan lives in ``api/catalog_reorg_plan.py``.

Dry run by default — everything runs inside a transaction that is rolled back, so the
printed report is exactly what ``--apply`` would do. Idempotent: re-running after a
successful ``--apply`` changes nothing.

Run AFTER migrations 0063/0064 (``Product.storage`` must already be filled in).

    python manage.py reorganize_catalog            # preview
    python manage.py reorganize_catalog --apply    # do it (take a DB backup first)
"""

from __future__ import annotations

import re
from collections import Counter

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from api import catalog_reorg_plan as plan
from api.models import CategoryGroup, Product, ProductCategory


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
    help = "Reorganise categories, groups, product names and frozen/ready variants."

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Write the changes. Without it the command only prints a preview.",
        )

    def handle(self, *args, **options):
        apply = options["apply"]
        self.changes = 0
        self.warnings: list[str] = []

        with transaction.atomic():
            self._merge_categories()
            self._strip_categories()
            self._rename_categories()
            self._clean_product_names()
            self._link_variant_families()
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

    # -- categories --------------------------------------------------------------------

    def _merge_categories(self) -> None:
        self._section("Merge categories")
        for source_id, target_id in plan.CATEGORY_MERGES.items():
            source = ProductCategory.objects.filter(pk=source_id).first()
            if source is None:
                self._say(f"  = #{source_id} already merged")
                continue
            expected = plan.CATEGORY_MERGE_SOURCE_NAMES.get(source_id)
            if expected and source.name != expected:
                self._warn(
                    f"Category #{source_id} is {source.name!r}, expected {expected!r} — not merged."
                )
                continue
            target = ProductCategory.objects.filter(pk=target_id).first()
            if target is None:
                self._warn(f"Merge target category #{target_id} is missing — #{source_id} not merged.")
                continue
            products = list(source.products.all())
            for product in products:
                product.categories.add(target)
            target.sold_quantity = (target.sold_quantity or 0) + (source.sold_quantity or 0)
            target.save(update_fields=["sold_quantity"])
            source.delete()
            self._change(
                f"{source.name!r} (#{source_id}) → {target.name!r} (#{target_id}), "
                f"{len(products)} product(s) moved, old category deleted"
            )

    def _strip_categories(self) -> None:
        self._section("Remove double tags")
        for strip_id, only_if_in_id in plan.CATEGORY_STRIPS:
            category = ProductCategory.objects.filter(pk=strip_id).first()
            if category is None:
                self._warn(f"Category #{strip_id} missing — strip skipped.")
                continue
            products = Product.objects.filter(categories__id=strip_id).filter(
                categories__id=only_if_in_id
            ).distinct()
            for product in products:
                product.categories.remove(category)
                self._change(f"{product.name!r} (#{product.id}): removed category #{strip_id}")
            if not products:
                self._say(f"  = nothing to strip for #{strip_id}")

    def _rename_categories(self) -> None:
        self._section("Rename categories")
        for category_id, (old_name, new_name) in plan.CATEGORY_RENAMES.items():
            category = ProductCategory.objects.filter(pk=category_id).first()
            if category is None:
                self._warn(f"Category #{category_id} ({old_name!r}) missing — not renamed.")
                continue
            if category.name == new_name:
                self._say(f"  = #{category_id} already {new_name!r}")
                continue
            if category.name != old_name:
                self._warn(
                    f"Category #{category_id} is {category.name!r}, expected {old_name!r} — not renamed."
                )
                continue
            category.name = new_name
            category.save(update_fields=["name"])
            self._change(f"#{category_id}: {old_name!r} → {new_name!r}")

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

    def _link_variant_families(self) -> None:
        self._section("Frozen / ready-to-eat families")
        planned_ids = set()
        for frozen_id, ready_id, shared_name in plan.VARIANT_FAMILIES:
            planned_ids |= {frozen_id, ready_id}
            frozen = Product.objects.filter(pk=frozen_id).first()
            ready = Product.objects.filter(pk=ready_id).first()
            if frozen is None or ready is None:
                self._warn(f"Family {shared_name!r}: product #{frozen_id} or #{ready_id} missing — skipped.")
                continue
            if frozen.storage != Product.Storage.FROZEN or ready.storage != Product.Storage.READY:
                self._warn(
                    f"Family {shared_name!r}: expected #{frozen_id} frozen and #{ready_id} ready, "
                    f"got {frozen.storage}/{ready.storage} — skipped."
                )
                continue
            outsiders = Product.objects.filter(variant_of__in=[frozen_id, ready_id]).exclude(
                pk__in=[frozen_id, ready_id]
            )
            if outsiders.exists():
                self._warn(f"Family {shared_name!r}: other products already linked to it — skipped.")
                continue

            if frozen.variant_of_id == ready.id or ready.variant_of_id == frozen.id:
                main = ready if frozen.variant_of_id == ready.id else frozen
            else:
                # The best-selling version is the card's main product.
                main = max(
                    (frozen, ready),
                    key=lambda p: (p.active, p.sold_quantity or 0, p.storage == "ready"),
                )
            other = ready if main is frozen else frozen

            notes = []
            for product in (frozen, ready):
                if product.name != shared_name:
                    notes.append(f"#{product.id} {product.name!r} → {shared_name!r}")
                    product.name = shared_name
            if main.variant_of_id is not None:
                main.variant_of = None
                notes.append(f"#{main.id} is main")
            if other.variant_of_id != main.id:
                other.variant_of = main
                notes.append(f"#{other.id} linked to #{main.id}")
            # Both versions share every category so filters find the family either way.
            union = set(frozen.categories.values_list("id", flat=True)) | set(
                ready.categories.values_list("id", flat=True)
            )
            for product in (frozen, ready):
                missing = union - set(product.categories.values_list("id", flat=True))
                if missing:
                    product.categories.add(*missing)
                    notes.append(f"#{product.id} +categories {sorted(missing)}")

            if notes:
                main.save(update_fields=["name", "variant_of"])
                other.save(update_fields=["name", "variant_of"])
                inactive = [f"#{p.id}" for p in (frozen, ready) if not p.active]
                suffix = f" (inactive: {', '.join(inactive)})" if inactive else ""
                self._change(f"{shared_name!r}: " + "; ".join(notes) + suffix)
            else:
                self._say(f"  = {shared_name!r} already linked")

        stray = Product.objects.filter(variant_of__isnull=False).exclude(pk__in=planned_ids)
        for product in stray:
            self._say(f"  (kept manual link #{product.id} → #{product.variant_of_id})")

    # -- groups ------------------------------------------------------------------------

    def _rebuild_groups(self) -> None:
        self._section("Category groups")
        frozen_group_id = int(getattr(settings, "FROZEN_CATEGORY_GROUP_ID", 2))
        post_group_id = int(getattr(settings, "POST_DELIVERY_CATEGORY_GROUP_ID", 1))
        reserved = {frozen_group_id, post_group_id}
        existing_category_ids = set(ProductCategory.objects.values_list("id", flat=True))
        kept_ids = set()

        for entry in plan.NAVIGATION_GROUPS:
            group = None
            if entry["id"] is not None and entry["id"] not in reserved:
                group = CategoryGroup.objects.filter(pk=entry["id"]).first()
            if group is None:
                group = CategoryGroup.objects.filter(name=entry["name"]).first()
            created = False
            if group is None:
                group = CategoryGroup.objects.create(name=entry["name"])
                created = True
            kept_ids.add(group.id)

            wanted = [cid for cid in entry["categories"] if cid in existing_category_ids]
            for cid in set(entry["categories"]) - set(wanted):
                self._warn(f"Group {entry['name']!r}: category #{cid} does not exist.")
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
        families = Product.objects.filter(variant_of__isnull=False).count()
        self._say(
            f"  Active products: {storage.get('frozen', 0)} frozen, "
            f"{storage.get('ready', 0)} ready to eat, {post} ship by post; "
            f"{families} variant link(s)."
        )

        names = Counter(
            (p.name.lower(), p.storage)
            for p in Product.objects.filter(active=True).only("name", "storage")
        )
        for (name, storage_value), n in names.items():
            if n > 1:
                self._warn(f"{n} active {storage_value} products named {name!r}.")
