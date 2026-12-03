"""
Admin names: a card (ProductFamily) is now called a "Product", and each SKU on it
(Product) a "Product variation". Display names only; no database change.
"""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0067_product_available_for"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="productfamily",
            options={
                "ordering": ["name"],
                "verbose_name": "Product",
                "verbose_name_plural": "Products",
            },
        ),
        migrations.AlterModelOptions(
            name="product",
            options={
                "ordering": ["name"],
                "verbose_name": "Product variation",
                "verbose_name_plural": "Product variations",
            },
        ),
    ]
