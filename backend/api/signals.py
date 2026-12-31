"""
Keep denormalised product sales counters aligned with orders and lines.

Rebuilds are batched per DB transaction (see ``schedule_product_sales_rebuild``).
Bulk status changes should use ``Order.objects.update(status=...)`` or
``bulk_set_order_status`` (``OrderQuerySet`` schedules rebuilds automatically).
"""

import logging

from django.core.cache import cache
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_delete, pre_save
from django.dispatch import receiver

from api.models import (
    CategoryGroup,
    Order,
    OrderItem,
    Product,
    ProductCategory,
    ProductFamily,
    ProductImage,
    ReviewImage,
)
from api.cache_utils import (
    CATEGORIES_LIST_CACHE_KEY,
    CATEGORY_GROUPS_LIST_CACHE_KEY,
    bump_products_cache_generation,
    localized_keys,
)
from api.services.product_sales import (
    collect_product_ids_for_order,
    schedule_product_sales_rebuild,
)

logger = logging.getLogger(__name__)

# Re-export for tests and other modules
__all__ = [
    "CATEGORIES_LIST_CACHE_KEY",
    "CATEGORY_GROUPS_LIST_CACHE_KEY",
    "invalidate_category_list_caches",
    "invalidate_product_list_caches",
]


def invalidate_product_list_caches() -> None:
    """Bump product list generation so all query-param keys refresh."""
    bump_products_cache_generation()


def invalidate_category_list_caches() -> None:
    """Drop storefront category/group list caches after admin edits."""
    cache.delete_many(
        localized_keys(CATEGORIES_LIST_CACHE_KEY) + localized_keys(CATEGORY_GROUPS_LIST_CACHE_KEY)
    )
    # Legacy keys from earlier API versions
    cache.delete("categories_list_v5")
    cache.delete("categories_list_v6")
    cache.delete("category_groups_list_v1")
    cache.delete("category_groups_list_v2")
    cache.delete("category_groups_list_v3")
    cache.delete("category_groups_list_v4")
    cache.delete(CATEGORIES_LIST_CACHE_KEY)  # single-language keys before translations
    cache.delete(CATEGORY_GROUPS_LIST_CACHE_KEY)


@receiver(pre_save, sender=OrderItem, dispatch_uid="api.orderitem_stash_product_for_sales")
def orderitem_stash_product_for_sales(sender, instance, **kwargs):
    """Detect product FK changes so we can rebuild counters for the old product too."""
    if not instance.pk:
        instance._sales_prev_product_id = None
        return
    update_fields = kwargs.get("update_fields")
    if update_fields is not None and "product_id" not in update_fields:
        instance._sales_prev_product_id = instance.product_id
        return
    instance._sales_prev_product_id = (
        OrderItem.objects.filter(pk=instance.pk).values_list("product_id", flat=True).first()
    )


@receiver(post_save, sender=OrderItem, dispatch_uid="api.orderitem_schedule_sales_rebuild")
def orderitem_schedule_sales_rebuild(sender, instance, **kwargs):
    ids: list[int] = []
    if instance.product_id:
        ids.append(int(instance.product_id))
    prev = getattr(instance, "_sales_prev_product_id", None)
    if prev is not None and prev != instance.product_id:
        ids.append(int(prev))
    schedule_product_sales_rebuild(ids)


@receiver(post_delete, sender=OrderItem, dispatch_uid="api.orderitem_delete_schedule_sales")
def orderitem_delete_schedule_sales(sender, instance, **kwargs):
    if instance.product_id:
        schedule_product_sales_rebuild([int(instance.product_id)])


@receiver(pre_save, sender=Order, dispatch_uid="api.order_stash_status_for_sales")
def order_stash_status_for_sales(sender, instance, **kwargs):
    """Remember persisted status so post_save can skip no-op rebuilds."""
    if kwargs.get("raw"):
        instance._sales_prev_order_status = instance.status
        return
    if not instance.pk:
        instance._sales_prev_order_status = None
        return
    update_fields = kwargs.get("update_fields")
    if update_fields is not None and "status" not in update_fields:
        instance._sales_prev_order_status = instance.status
        return
    instance._sales_prev_order_status = (
        Order.objects.filter(pk=instance.pk).values_list("status", flat=True).first()
    )


@receiver(post_save, sender=Order, dispatch_uid="api.order_schedule_sales_on_status_change")
def order_schedule_sales_on_status_change(sender, instance, **kwargs):
    """Refresh line products only when order status may affect sold totals."""
    previous = getattr(instance, "_sales_prev_order_status", None)
    if previous == instance.status:
        return
    try:
        schedule_product_sales_rebuild(collect_product_ids_for_order(instance))
    except Exception:
        logger.exception(
            "order_schedule_sales_on_status_change failed for order_id=%s",
            getattr(instance, "pk", None),
        )


@receiver(post_save, sender=Product, dispatch_uid="api.product_list_cache_clear")
@receiver(post_delete, sender=Product, dispatch_uid="api.product_list_delete_cache_clear")
@receiver(post_save, sender=ProductImage, dispatch_uid="api.product_image_cache_invalidate")
@receiver(post_delete, sender=ProductImage, dispatch_uid="api.product_image_delete_cache_invalidate")
def product_invalidate_list_cache(sender, instance, **kwargs):
    invalidate_product_list_caches()
    if sender is Product:
        # Shelf and section counts ("Salads 13") come from the category lists, which are
        # cached for an hour: a product switched on or off must show up in them too.
        invalidate_category_list_caches()


@receiver(pre_delete, sender=ReviewImage, dispatch_uid="api.review_image_r2_delete")
def review_image_delete_from_r2(sender, instance, **kwargs):
    """
    Remove the file from Cloudflare R2 whenever a ReviewImage row is deleted.

    Covers instance.delete(), QuerySet.delete(), and CASCADE when a review is
    deleted (Django emits pre_delete for collected related objects).
    """
    instance.delete_from_r2()


@receiver(post_save, sender=ProductCategory, dispatch_uid="api.product_category_cache_clear")
@receiver(post_delete, sender=ProductCategory, dispatch_uid="api.product_category_delete_cache_clear")
def product_category_invalidate_list_cache(sender, instance, **kwargs):
    invalidate_category_list_caches()
    invalidate_product_list_caches()


@receiver(post_save, sender=CategoryGroup, dispatch_uid="api.category_group_cache_clear")
@receiver(post_delete, sender=CategoryGroup, dispatch_uid="api.category_group_delete_cache_clear")
def category_group_invalidate_list_caches(sender, instance, **kwargs):
    invalidate_category_list_caches()
    invalidate_product_list_caches()


@receiver(
    m2m_changed,
    sender=CategoryGroup.categories.through,
    dispatch_uid="api.category_group_m2m_cache_clear",
)
def category_group_categories_changed(sender, instance, action, **kwargs):
    if action in ("post_add", "post_remove", "post_clear") and isinstance(
        instance, CategoryGroup
    ):
        invalidate_category_list_caches()
        invalidate_product_list_caches()


# --- product families ----------------------------------------------------------------


@receiver(post_save, sender=ProductFamily, dispatch_uid="api.product_family_cache_clear")
@receiver(post_delete, sender=ProductFamily, dispatch_uid="api.product_family_delete_cache_clear")
def product_family_invalidate_caches(sender, instance, **kwargs):
    invalidate_product_list_caches()


@receiver(post_save, sender=ProductFamily, dispatch_uid="api.product_family_promo_sync")
def product_family_promo_changed(sender, instance, **kwargs):
    """The card's promo group is the source of truth: copy it to every SKU."""
    if kwargs.get("raw"):
        return
    from api.services.product_families import sync_family_promo

    sync_family_promo(instance)


@receiver(
    m2m_changed,
    sender=ProductFamily.categories.through,
    dispatch_uid="api.product_family_categories_changed",
)
@receiver(
    m2m_changed,
    sender=ProductFamily.frozen_categories.through,
    dispatch_uid="api.product_family_frozen_categories_changed",
)
def product_family_categories_changed(sender, instance, action, reverse, **kwargs):
    """Family categories are the source of truth: copy them to every SKU."""
    if reverse or action not in ("post_add", "post_remove", "post_clear"):
        return
    from api.services.product_families import sync_family_categories

    sync_family_categories(instance)
    invalidate_category_list_caches()
    invalidate_product_list_caches()


@receiver(post_save, sender=Product, dispatch_uid="api.product_family_adopt_categories")
def product_adopt_family_categories(sender, instance, **kwargs):
    """A product joining a family takes the family's categories and promo group."""
    if kwargs.get("raw") or not instance.family_id:
        return
    from api.services.product_families import sync_product_categories, sync_product_promo

    sync_product_promo(instance)
    if sync_product_categories(instance):
        invalidate_category_list_caches()


@receiver(
    m2m_changed,
    sender=Product.categories.through,
    dispatch_uid="api.product_categories_cache_clear",
)
def product_categories_invalidate_caches(sender, instance, action, **kwargs):
    """Shelf membership shows in every listing, search and card: refresh them."""
    if action in ("post_add", "post_remove", "post_clear"):
        invalidate_product_list_caches()
        invalidate_category_list_caches()


@receiver(
    m2m_changed,
    sender=Product.categories.through,
    dispatch_uid="api.product_categories_follow_family",
)
def product_categories_follow_family(sender, instance, action, reverse, **kwargs):
    """Manual category edits on a family SKU are reset to the family's categories."""
    if (
        reverse
        or action not in ("post_add", "post_remove", "post_clear")
        or not isinstance(instance, Product)
        or not instance.family_id
        or getattr(instance, "_syncing_categories", False)
    ):
        return
    from api.services.product_families import sync_product_categories

    sync_product_categories(instance)
