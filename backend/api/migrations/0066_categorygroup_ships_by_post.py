"""
"Delivery by post" shortcut tile.

``CategoryGroup.ships_by_post`` turns a group into a storefront shortcut (like the
"Frozen" tile): it lists every product that can be sent by post (``?ships_by_post=1``)
instead of child categories. The data step creates that tile once, so the shop and the
home page show it as soon as this migration has run; its photo and name are managed in
the admin (Category groups). It is skipped when a post tile already exists.
"""

from django.db import migrations, models

TILE_NAME = "Delivery by post"


def create_post_tile(apps, schema_editor):
    CategoryGroup = apps.get_model("api", "CategoryGroup")
    if CategoryGroup.objects.filter(ships_by_post=True).exists():
        return
    # The old category-based "Delivery by post" group still exists when the catalogue
    # reorganisation has not been applied yet: it goes away with that command, so do
    # not add a second tile next to it.
    if CategoryGroup.objects.filter(name__icontains="post").exists():
        return
    CategoryGroup.objects.create(name=TILE_NAME, ships_by_post=True)


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0065_family_promo_group"),
    ]

    operations = [
        migrations.AddField(
            model_name="categorygroup",
            name="ships_by_post",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "Optional. When ticked, this group is a storefront shortcut tile "
                    "(e.g. 'Delivery by post') that lists every product that can be sent by post "
                    "instead of its child categories. Leave child categories empty for such groups."
                ),
            ),
        ),
        migrations.RunPython(create_post_tile, migrations.RunPython.noop),
    ]
