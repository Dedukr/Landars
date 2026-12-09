"""
Main Dishes keeps fresh products only: frozen cutlets and meatballs move to the
"Marinated Meat for Grill" shelf.

Cutlets and Meatballs stay one card each (one product page, fresh / frozen switch);
their ``frozen_categories`` now point at the marinated shelf. Frozen products on Main
Dishes that are not on a card move there too.

Data only, idempotent, and a no-op on a database without either shelf.
"""

from django.db import migrations
from django.db.models import Sum

MAIN_SHELF_NAME = "Main Dishes"
MARINATED_SHELF_NAME = "Marinated Meat for Grill"
FROZEN = "frozen"
# Frozen copy of ``api.services.product_sales.SOLD_ORDER_STATUSES`` at the time of writing.
SOLD_ORDER_STATUSES = ("paid",)


def move_frozen(apps, schema_editor):
    ProductCategory = apps.get_model("api", "ProductCategory")
    Product = apps.get_model("api", "Product")
    ProductFamily = apps.get_model("api", "ProductFamily")
    OrderItem = apps.get_model("api", "OrderItem")

    main = ProductCategory.objects.filter(name=MAIN_SHELF_NAME).first()
    marinated = ProductCategory.objects.filter(name=MARINATED_SHELF_NAME).first()
    if main is None or marinated is None:
        return

    # Historical models fire no app signals: set the products' shelves here as well.
    for family in ProductFamily.objects.filter(categories=main):
        if not Product.objects.filter(family=family, storage=FROZEN).exists():
            continue
        family.frozen_categories.set([marinated])
        for product in Product.objects.filter(family=family, storage=FROZEN):
            product.categories.set([marinated])

    for product in Product.objects.filter(categories=main, storage=FROZEN, family__isnull=True):
        product.categories.remove(main)
        product.categories.add(marinated)

    # Shelves are ordered by sales on the storefront: recount both.
    for shelf in (main, marinated):
        sold = OrderItem.objects.filter(
            product__categories=shelf, order__status__in=SOLD_ORDER_STATUSES
        ).aggregate(total=Sum("quantity"))["total"]
        shelf.sold_quantity = max(0, int(sold or 0))
        shelf.save(update_fields=["sold_quantity"])


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0078_productfamily_frozen_categories"),
    ]

    operations = [
        migrations.RunPython(move_frozen, migrations.RunPython.noop),
    ]
