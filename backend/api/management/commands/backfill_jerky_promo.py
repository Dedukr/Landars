"""
Flag products for the Jerky 5+1 promotion (``promo_group = jerky_5_1``).

Eligibility is the product's ``promo_group``; a product on a card takes it from the
card, so for carded products set it on the product family instead (admin: Product
families → "Promo group"). This command is for the one-off bulk case:

  python manage.py backfill_jerky_promo --list
  python manage.py backfill_jerky_promo --from-category "Meat Snacks" --name-contains jerky --dry-run

Safe to re-run; ``--dry-run`` and ``--list`` never write.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from api.models import Product, ProductCategory
from api.services.promotions import JERKY_5_1


class Command(BaseCommand):
    help = "List or bulk-flag products for Jerky 5+1 (Product.promo_group)."

    def add_arguments(self, parser):
        parser.add_argument("--list", action="store_true", help="List flagged products and exit.")
        parser.add_argument("--from-category", metavar="NAME", help="Flag products of this category.")
        parser.add_argument("--from-category-id", type=int, help="Same, by category id.")
        parser.add_argument(
            "--name-contains",
            default="jerky",
            help="Only products whose name contains this text (default: jerky).",
        )
        parser.add_argument("--active-only", action="store_true", help="Skip inactive products.")
        parser.add_argument("--dry-run", action="store_true", help="Report only, write nothing.")

    def _list(self) -> None:
        products = Product.objects.filter(promo_group=JERKY_5_1.group).order_by("name")
        self.stdout.write(f"{products.count()} product(s) flagged for {JERKY_5_1.label}:")
        for product in products:
            where = f"card {product.family.name!r}" if product.family_id else "single"
            flag = "" if product.active else "  [inactive — not earning]"
            self.stdout.write(f"  - {product.name!r} (id={product.id}, {where}){flag}")

    def _source(self, options) -> ProductCategory:
        if options["from_category_id"] is not None:
            category = ProductCategory.objects.filter(pk=options["from_category_id"]).first()
            if category is None:
                raise CommandError(f"No category with id={options['from_category_id']}.")
            return category
        name = (options["from_category"] or "").strip()
        if not name:
            raise CommandError("Pass --list, --from-category or --from-category-id.")
        matches = list(ProductCategory.objects.filter(name__iexact=name))
        if len(matches) != 1:
            raise CommandError(f"{len(matches)} categories named {name!r}; use --from-category-id.")
        return matches[0]

    @transaction.atomic
    def handle(self, *args, **options):
        if options["list"]:
            self._list()
            return
        category = self._source(options)
        needle = options["name_contains"].lower()
        products = [
            p
            for p in category.products.all().order_by("name")
            if needle in p.name.lower() and (p.active or not options["active_only"])
        ]
        changed = 0
        for product in products:
            if product.promo_group == JERKY_5_1.group:
                self.stdout.write(f"  = {product.name!r} (id={product.id}) already flagged")
                continue
            self.stdout.write(f"  * {product.name!r} (id={product.id}) -> {JERKY_5_1.group}")
            if product.family_id:
                self.stdout.write(
                    self.style.WARNING(
                        f"    on card {product.family.name!r}: the card's promo group will "
                        "win — set it on the product family."
                    )
                )
            changed += 1
            if not options["dry_run"]:
                product.promo_group = JERKY_5_1.group
                product.save(update_fields=["promo_group"])
        verb = "Would flag" if options["dry_run"] else "Flagged"
        self.stdout.write(self.style.SUCCESS(f"{verb} {changed} product(s)."))
