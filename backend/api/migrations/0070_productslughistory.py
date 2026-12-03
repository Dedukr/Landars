"""
Product slugs now follow renames; the addresses a product used to have are kept in
``ProductSlugHistory`` so old links still open it (and redirect to the current one).
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0069_product_slug"),
    ]

    operations = [
        migrations.AlterField(
            model_name="product",
            name="slug",
            field=models.SlugField(
                blank=True,
                editable=False,
                help_text=(
                    "Page address (/product/<slug>). Built from the name, filling, size "
                    "and storage and updated when they change; old addresses keep "
                    "redirecting."
                ),
                max_length=255,
                null=True,
                unique=True,
            ),
        ),
        migrations.CreateModel(
            name="ProductSlugHistory",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("slug", models.SlugField(max_length=255, unique=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "product",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="old_slugs",
                        to="api.product",
                    ),
                ),
            ],
            options={
                "verbose_name": "Old product address",
                "verbose_name_plural": "Old product addresses",
            },
        ),
    ]
