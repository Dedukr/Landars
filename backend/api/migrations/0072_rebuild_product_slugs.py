"""
Rebuild every product slug with the rule from ``Product.build_slug`` that no longer
repeats the filling and size the name already says
("cabbage-rolls-stuffed-with-chicken-chicken-frozen" -> "...-with-chicken-frozen").

``save()`` only rebuilds a slug when the product is saved, so products nobody touched
kept the old address. Each old address goes to ``ProductSlugHistory``, so existing
links keep opening the product and redirect to the new one.

The rule is copied here on purpose: a migration must keep doing the same thing even
after ``api/models.py`` changes.
"""

import re

from django.db import migrations
from django.utils.text import slugify

FILLER_WORDS = frozenset({"a", "an", "and", "in", "of", "the", "with"})


def slug_words(text):
    return [w for w in slugify(re.sub(r"[^\w\s-]", " ", text or "")).split("-") if w]


def word_stem(word):
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


def slug_base(product):
    words = slug_words(product.name)
    known = {word_stem(w) for w in words}
    compact_name = "".join(words)
    for extra in (product.filling, product.size):
        extra_words = slug_words(extra)
        if any(ch.isdigit() for ch in "".join(extra_words)):
            if "".join(extra_words) in compact_name:
                continue
        fresh = [w for w in extra_words if word_stem(w) not in known and w not in FILLER_WORDS]
        words.extend(fresh)
        known.update(word_stem(w) for w in fresh)
    if product.storage == "frozen":
        words.append("frozen")
    base = "-".join(w for w in words if w)[:240].strip("-") or "product"
    if base.isdigit():
        base = f"product-{base}"
    return base


def rebuild_slugs(apps, schema_editor):
    Product = apps.get_model("api", "Product")
    ProductSlugHistory = apps.get_model("api", "ProductSlugHistory")

    # Lower ids keep the plain address and later twins get "-2", "-3", the same as
    # build_slug() gives when products are saved one by one. Like build_slug(), a
    # product never takes an address another product is live on now: that link must
    # keep opening the product it opens today (an old address in the history may be
    # taken, as on save).
    new_slugs, used = {}, set()
    products = list(Product.objects.order_by("id"))
    live_owner = {p.slug: p.pk for p in products if p.slug}
    for product in products:
        base = slug_base(product)
        candidate, n = base, 2
        while candidate in used or live_owner.get(candidate, product.pk) != product.pk:
            candidate = f"{base}-{n}"
            n += 1
        used.add(candidate)
        new_slugs[product.pk] = candidate

    changed = [p for p in products if p.slug != new_slugs[p.pk]]
    if not changed:
        return

    # Free the old addresses first: one product's new slug may be another's old one.
    Product.objects.filter(pk__in=[p.pk for p in changed]).update(slug=None)
    for product in changed:
        Product.objects.filter(pk=product.pk).update(slug=new_slugs[product.pk])

    # A live address is never a redirect.
    ProductSlugHistory.objects.filter(slug__in=used).delete()
    for product in changed:
        if product.slug and product.slug not in used:
            ProductSlugHistory.objects.update_or_create(
                slug=product.slug, defaults={"product_id": product.pk}
            )


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0071_alter_productfamily_categories"),
    ]

    operations = [
        # Reversing keeps the new slugs: the old ones still redirect through the history.
        migrations.RunPython(rebuild_slugs, migrations.RunPython.noop),
    ]
