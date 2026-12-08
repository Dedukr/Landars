"""
Give Cabbage Rolls and Stuffed Peppers their own shelves, out of "Main Dishes".

The shop shows every version of a dish as its own card, so each of these dishes now
fills a shelf of its own (7 and 6 cards). Both shelves join the "Ready Meals" section,
next to Main Dishes.

Data only, idempotent, and a no-op on a database without the Main Dishes shelf.
"""

from django.db import migrations
from django.db.models import Sum

MAIN_SHELF_NAME = "Main Dishes"
CABBAGE_ROLLS = "Cabbage Rolls"
STUFFED_PEPPERS = "Stuffed Peppers"
# Frozen copy of ``api.services.product_sales.SOLD_ORDER_STATUSES`` at the time of writing.
SOLD_ORDER_STATUSES = ("paid",)


def shelf_for(name: str) -> str | None:
    name = name.lower()
    if "cabbage roll" in name:
        return CABBAGE_ROLLS
    if "stuffed pepper" in name:
        return STUFFED_PEPPERS
    return None


def split(apps, schema_editor):
    ProductCategory = apps.get_model("api", "ProductCategory")
    CategoryGroup = apps.get_model("api", "CategoryGroup")
    Product = apps.get_model("api", "Product")
    ProductFamily = apps.get_model("api", "ProductFamily")
    OrderItem = apps.get_model("api", "OrderItem")

    main = ProductCategory.objects.filter(name=MAIN_SHELF_NAME).first()
    if main is None:
        return

    shelves = {}
    for name in (CABBAGE_ROLLS, STUFFED_PEPPERS):
        shelves[name], _ = ProductCategory.objects.get_or_create(name=name)

    def move(obj, name) -> bool:
        target = shelf_for(name)
        if target is None:
            return False
        obj.categories.remove(main)
        obj.categories.add(shelves[target])
        return True

    # A card's categories are the source of truth for its products (integrity rule C1):
    # move the card by its name, then its products with it.
    for family in ProductFamily.objects.filter(categories=main):
        if move(family, family.name):
            wanted = set(family.categories.values_list("pk", flat=True))
            for product in Product.objects.filter(family=family):
                product.categories.set(wanted)

    for product in Product.objects.filter(categories=main, family__isnull=True):
        move(product, product.name)

    # Shelves are ordered by sales on the storefront: recount them for the new split.
    for shelf in (main, *shelves.values()):
        sold = OrderItem.objects.filter(
            product__categories=shelf, order__status__in=SOLD_ORDER_STATUSES
        ).aggregate(total=Sum("quantity"))["total"]
        shelf.sold_quantity = max(0, int(sold or 0))
        shelf.save(update_fields=["sold_quantity"])

    for group in CategoryGroup.objects.filter(categories=main):
        group.categories.add(*shelves.values())


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0076_split_dumpling_shelves"),
    ]

    operations = [
        migrations.RunPython(split, migrations.RunPython.noop),
    ]
