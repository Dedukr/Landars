"""
Backfill ``Product.storage`` and ``Product.ships_by_post`` from the legacy data.

- storage = "frozen" when the product name, or one of its categories' names, contains
  "frozen" (e.g. "Frozen Dumplings", "Frozen Stuffed Peppers"). This deliberately does
  NOT reuse the old "Frozen products" CategoryGroup membership: that group contained
  "Cheesecakes" and "Souses,Spreads,Pates", which wrongly counted chilled cheesecakes
  and jarred/chilled sauces as frozen.
- ships_by_post = True when the product is in a category of the legacy post-delivery
  CategoryGroup (``POST_DELIVERY_CATEGORY_GROUP_ID``, default 1) — unchanged behaviour.
"""

from django.conf import settings
from django.db import migrations
from django.db.models import Q


def backfill(apps, schema_editor):
    Product = apps.get_model("api", "Product")
    CategoryGroup = apps.get_model("api", "CategoryGroup")

    frozen_q = Q(name__icontains="frozen") | Q(categories__name__icontains="frozen")
    frozen_ids = set(Product.objects.filter(frozen_q).values_list("id", flat=True))
    Product.objects.filter(id__in=frozen_ids).update(storage="frozen")
    Product.objects.exclude(id__in=frozen_ids).update(storage="ready")

    post_group_id = int(getattr(settings, "POST_DELIVERY_CATEGORY_GROUP_ID", 1))
    group = CategoryGroup.objects.filter(pk=post_group_id).first()
    if group is not None:
        post_category_ids = list(group.categories.values_list("id", flat=True))
        if post_category_ids:
            Product.objects.filter(categories__id__in=post_category_ids).update(
                ships_by_post=True
            )


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0063_product_storage_and_variants"),
    ]

    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
