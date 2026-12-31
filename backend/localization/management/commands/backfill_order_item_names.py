"""Give existing order lines their Russian / Ukrainian names (once, after translating)."""

from django.core.management.base import BaseCommand
from django.db.models import Q

from api.models import OrderItem
from localization.content import storage_suffix

# English storage notes ``Product.display_name`` appended when the line was bought.
ENGLISH_SUFFIXES = {" (Frozen)": "frozen", " (Fresh)": "ready"}


def historic_name(line, language: str) -> str:
    """The line's name in ``language``, with the storage note it had when bought."""
    name = (getattr(line.product, f"name_{language}", "") or "").strip()
    if not name:
        return ""
    english = line.item_name or ""
    for suffix, storage in ENGLISH_SUFFIXES.items():
        if english.endswith(suffix):
            return f"{name} ({storage_suffix(storage, language)})"[:300]
    return name[:300]


class Command(BaseCommand):
    help = (
        "Fill item_name_ru / item_name_uk of order lines that have none, from the product's "
        "current translation. Lines whose product has no translation yet (or was deleted) "
        "are skipped: they keep showing the English name. Safe to run again."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--batch-size", type=int, default=500)

    def handle(self, *args, **opts):
        lines = (
            OrderItem.objects.filter(product__isnull=False)
            .filter(Q(item_name_ru="") | Q(item_name_uk=""))
            .select_related("product")
            .order_by("pk")
        )
        updated = 0
        batch: list[OrderItem] = []
        for line in lines.iterator(chunk_size=opts["batch_size"]):
            changed = False
            for lang in ("ru", "uk"):
                field = f"item_name_{lang}"
                if not getattr(line, field):
                    value = historic_name(line, lang)
                    if value:
                        setattr(line, field, value)
                        changed = True
            if changed:
                batch.append(line)
            if len(batch) >= opts["batch_size"]:
                updated += self._flush(batch, opts["dry_run"])
                batch = []
        updated += self._flush(batch, opts["dry_run"])
        verb = "Would update" if opts["dry_run"] else "Updated"
        self.stdout.write(self.style.SUCCESS(f"{verb} {updated} order line(s)."))

    def _flush(self, batch, dry_run: bool) -> int:
        if batch and not dry_run:
            # bulk_update: no save(), so orders are not re-weighed / re-priced.
            OrderItem.objects.bulk_update(batch, ["item_name_ru", "item_name_uk"])
        return len(batch)
