"""
Category group helpers and product-filter category expansion.
"""

from __future__ import annotations

from collections.abc import Iterable


def category_ids_for_group(group_id: int) -> list[int]:
    """All category PKs assigned to a :class:`~api.models.CategoryGroup`."""
    from api.models import CategoryGroup

    if not group_id:
        return []
    group = (
        CategoryGroup.objects.filter(pk=int(group_id))
        .prefetch_related("categories")
        .first()
    )
    if not group:
        return []
    return list(group.categories.values_list("id", flat=True))


def expand_category_ids_for_product_filter(category_ids: Iterable[int]) -> list[int]:
    """
    Normalize a set of selected category ids for product filtering.

    ``ProductCategory`` rows are flat leaves (no parent/child tree), so a selected id
    normally only matches itself. The one exception is a category that was merged into
    another by the 2026-11 catalogue reorganisation (``reorganize_catalog``): old shop
    links such as ``?categories=30`` are redirected to the surviving category — but only
    while the old id no longer exists, so a fresh database can never be affected.
    """
    from api.catalog_reorg_plan import CATEGORY_MERGES

    ids: set[int] = {int(i) for i in category_ids if i is not None}
    merged = {i for i in ids if i in CATEGORY_MERGES}
    if merged:
        from api.models import ProductCategory

        existing = set(
            ProductCategory.objects.filter(id__in=merged).values_list("id", flat=True)
        )
        for old_id in merged - existing:
            ids.discard(old_id)
            ids.add(CATEGORY_MERGES[old_id])
    return sorted(ids)


def storage_filter_for_group(group_id: int) -> str:
    """
    Storage value (``"frozen"`` / ``"ready"``) when the group is a storage shortcut tile,
    else ``""``.
    """
    from api.models import CategoryGroup

    if not group_id:
        return ""
    value = (
        CategoryGroup.objects.filter(pk=int(group_id))
        .values_list("storage_filter", flat=True)
        .first()
    )
    return value or ""
