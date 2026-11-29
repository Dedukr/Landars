"""
Jerky 5+1 moves from "is in the Jerky category" to ``promo_group`` on the product
(and on its card).

Before this migration eligibility was membership of the Jerky leaf category and
``Product.promo_group`` was ignored (legacy values may still sit in it). To keep every
basket exactly as before, the data step makes ``promo_group`` mirror the category:
products in it get ``jerky_5_1``, every other product gets an empty value.
"""

import os

from django.db import migrations, models

JERKY = "jerky_5_1"


def mirror_jerky_category(apps, schema_editor):
    Product = apps.get_model("api", "Product")
    ProductCategory = apps.get_model("api", "ProductCategory")
    ProductFamily = apps.get_model("api", "ProductFamily")

    category_id = int(os.getenv("JERKY_PROMO_CATEGORY_ID", "0") or 0)
    if category_id:
        category = ProductCategory.objects.filter(pk=category_id).first()
    else:
        name = (os.getenv("JERKY_PROMO_CATEGORY_NAME", "Jerky") or "Jerky").strip()
        category = ProductCategory.objects.filter(name__iexact=name).order_by("id").first()

    if category is None:
        Product.objects.exclude(promo_group="").update(promo_group="")
        return

    member_ids = list(category.products.values_list("id", flat=True))
    Product.objects.exclude(id__in=member_ids).exclude(promo_group="").update(promo_group="")
    Product.objects.filter(id__in=member_ids).exclude(promo_group=JERKY).update(
        promo_group=JERKY
    )

    # A card is on the promotion when every product on it is.
    for family in ProductFamily.objects.all():
        ids = list(Product.objects.filter(family_id=family.id).values_list("id", flat=True))
        if ids and set(ids) <= set(member_ids):
            family.promo_group = JERKY
            family.save(update_fields=["promo_group"])


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0064_backfill_product_storage"),
    ]

    operations = [
        migrations.AddField(
            model_name="productfamily",
            name="promo_group",
            field=models.CharField(
                blank=True,
                choices=[("jerky_5_1", "Jerky 5+1 (buy 5 get 1 free)")],
                default="",
                help_text=(
                    "Multi-buy promotion for the whole card (Jerky 5+1). Copied to every "
                    "product in the card automatically."
                ),
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="product",
            name="promo_group",
            field=models.CharField(
                blank=True,
                choices=[("jerky_5_1", "Jerky 5+1 (buy 5 get 1 free)")],
                db_index=True,
                default="",
                help_text=(
                    "Multi-buy promotion this product takes part in (Jerky 5+1). Products "
                    "on a card take it from the card (set it on the product family)."
                ),
                max_length=32,
            ),
        ),
        migrations.RunPython(mirror_jerky_category, migrations.RunPython.noop),
    ]
