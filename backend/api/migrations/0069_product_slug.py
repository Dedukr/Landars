"""
Product page address: a unique ``slug`` built from name + filling + size (+ "frozen").

Added nullable, backfilled for every existing product, then made unique. The slug is
generated once and kept on rename so links never break.
"""

from django.db import migrations, models
from django.utils.text import slugify


def backfill_slugs(apps, schema_editor):
    Product = apps.get_model("api", "Product")
    used = set()
    for product in Product.objects.order_by("id"):
        parts = [product.name, product.filling, product.size]
        if product.storage == "frozen":
            parts.append("frozen")
        base = slugify(" ".join(p for p in parts if p))[:240].strip("-") or "product"
        if base.isdigit():
            base = f"product-{base}"
        candidate, n = base, 2
        while candidate in used:
            candidate = f"{base}-{n}"
            n += 1
        used.add(candidate)
        Product.objects.filter(pk=product.pk).update(slug=candidate)


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0068_rename_product_admin_names"),
    ]

    operations = [
        migrations.AddField(
            model_name="product",
            name="slug",
            field=models.SlugField(
                blank=True,
                editable=False,
                help_text=(
                    "Page address (/product/<slug>). Built once from the name, filling, "
                    "size and storage and kept when the product is renamed, so links do "
                    "not break."
                ),
                max_length=255,
                null=True,
                db_index=False,
            ),
        ),
        migrations.RunPython(backfill_slugs, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="product",
            name="slug",
            field=models.SlugField(
                blank=True,
                editable=False,
                help_text=(
                    "Page address (/product/<slug>). Built once from the name, filling, "
                    "size and storage and kept when the product is renamed, so links do "
                    "not break."
                ),
                max_length=255,
                null=True,
                unique=True,
            ),
        ),
    ]
