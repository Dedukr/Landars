"""
Split the "Pelmeni & Varenyky" shelf into three shelves: Pelmeni, Varenyky, Chebureky.

The shop now shows every version of a dish as its own card, so each kind of dumpling
gets its own shelf. All three stay in the same navigation section, renamed to match.

Data only, idempotent, and a no-op on a database without the old shelf (fresh / test).
"""

from django.db import migrations
from django.db.models import Sum

OLD_SHELF_NAME = "Pelmeni & Varenyky"
PELMENI = "Pelmeni"
VARENYKY = "Varenyky"
CHEBUREKY = "Chebureky"
SECTION_NAME = "Pelmeni, Varenyky & Chebureky"
# Frozen copy of ``api.services.product_sales.SOLD_ORDER_STATUSES`` at the time of writing.
SOLD_ORDER_STATUSES = ("paid",)


def shelf_for(product_name: str) -> str:
    name = product_name.lower()
    if "chebure" in name:
        return CHEBUREKY
    if "varenyk" in name:
        return VARENYKY
    return PELMENI


def split(apps, schema_editor):
    ProductCategory = apps.get_model("api", "ProductCategory")
    CategoryGroup = apps.get_model("api", "CategoryGroup")
    Product = apps.get_model("api", "Product")
    ProductFamily = apps.get_model("api", "ProductFamily")
    OrderItem = apps.get_model("api", "OrderItem")

    old = ProductCategory.objects.filter(name=OLD_SHELF_NAME).first()
    if old is None:
        return

    # The old shelf keeps its id (old shop links keep working) and becomes "Pelmeni".
    old.name = PELMENI
    old.save(update_fields=["name"])
    shelves = {PELMENI: old}
    for name in (VARENYKY, CHEBUREKY):
        shelves[name], _ = ProductCategory.objects.get_or_create(name=name)

    def move(obj, name):
        target = shelves[shelf_for(name)]
        if target.pk != old.pk:
            obj.categories.remove(old)
            obj.categories.add(target)

    # A card's categories are the source of truth for its products (integrity rule C1):
    # move the card by its name, then its products with it.
    for family in ProductFamily.objects.filter(categories=old):
        move(family, family.name)
        wanted = set(family.categories.values_list("pk", flat=True))
        for product in Product.objects.filter(family=family):
            product.categories.set(wanted)

    for product in Product.objects.filter(categories=old, family__isnull=True):
        move(product, product.name)

    # Shelves are ordered by sales on the storefront: recount them for the new split.
    for shelf in shelves.values():
        sold = OrderItem.objects.filter(
            product__categories=shelf, order__status__in=SOLD_ORDER_STATUSES
        ).aggregate(total=Sum("quantity"))["total"]
        shelf.sold_quantity = max(0, int(sold or 0))
        shelf.save(update_fields=["sold_quantity"])

    for group in CategoryGroup.objects.filter(categories=old):
        group.categories.add(shelves[VARENYKY], shelves[CHEBUREKY])
        if group.name == OLD_SHELF_NAME:
            group.name = SECTION_NAME
            group.save(update_fields=["name"])


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0075_storage_label_fresh"),
    ]

    operations = [
        migrations.RunPython(split, migrations.RunPython.noop),
    ]
