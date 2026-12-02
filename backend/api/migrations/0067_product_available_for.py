"""
Per-product order-type availability.

``Product.available_for`` says which order types (regular / Christmas / New Year) a
product can be ordered for. Every existing product gets ``all`` (the default), so
nothing changes until an admin restricts a product.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0066_categorygroup_ships_by_post"),
    ]

    operations = [
        migrations.AddField(
            model_name="product",
            name="available_for",
            field=models.CharField(
                choices=[
                    ("all", "All orders (regular, Christmas and New Year)"),
                    ("christmas", "Christmas orders only"),
                    ("new_year", "New Year orders only"),
                    ("christmas_new_year", "Christmas and New Year orders only"),
                ],
                default="all",
                help_text=(
                    "Which orders can include this product. Anything but 'All orders' "
                    "hides it from regular orders; it appears while Christmas / New Year "
                    "ordering is open (Holiday events) and the customer picks that order type."
                ),
                max_length=20,
            ),
        ),
    ]
