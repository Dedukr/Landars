from decimal import Decimal

from account.serializers import AddressSerializer
from django.db import transaction
from django.db.models import Q
from django.utils.text import slugify
from rest_framework import serializers
from shipping.models import Shipment

from .models import (
    Cart,
    CartItem,
    CategoryGroup,
    Order,
    OrderItem,
    Product,
    ProductCategory,
    ProductImage,
    ProductReview,
    ReviewImage,
    Wishlist,
    WishlistItem,
)
from .validators import ProductImageValidationMixin
from api.services.product_sales import SOLD_ORDER_STATUSES


class CategoryGroupSerializer(serializers.ModelSerializer):
    category_ids = serializers.SerializerMethodField()
    category_names = serializers.SerializerMethodField()
    products_count = serializers.SerializerMethodField()

    class Meta:
        model = CategoryGroup
        fields = [
            "id",
            "name",
            "description",
            "image_url",
            "category_ids",
            "category_names",
            "products_count",
            "storage_filter",
            "ships_by_post",
        ]

    def get_category_ids(self, obj):
        return list(obj.categories.values_list("id", flat=True).order_by("id"))

    def get_category_names(self, obj):
        return list(obj.categories.values_list("name", flat=True).order_by("name"))

    def get_products_count(self, obj):
        counts = self.context.get("products_count", {})
        if counts:
            return counts.get(obj.id, 0)
        return sum(c.get_product_count() for c in obj.categories.all())


class CategorySerializer(serializers.ModelSerializer):
    products_count = serializers.SerializerMethodField()
    image_url = serializers.SerializerMethodField()
    top_seller_sold_quantity = serializers.SerializerMethodField()

    class Meta:
        model = ProductCategory
        fields = [
            "id",
            "name",
            "description",
            "sold_quantity",
            "products_count",
            "image_url",
            "top_seller_sold_quantity",
        ]

    def get_products_count(self, obj):
        return self.context.get("products_count", {}).get(obj.id, 0)

    def get_image_url(self, obj):
        # Prefer the category's own image; fall back to top-seller product image.
        if obj.image_url:
            return obj.image_url
        return self.context.get("top_seller_image", {}).get(obj.id)

    def get_top_seller_sold_quantity(self, obj):
        return self.context.get("top_seller_sold_quantity", {}).get(obj.id, 0)


class ProductImageSerializer(serializers.ModelSerializer):
    is_primary = serializers.SerializerMethodField()

    class Meta:
        model = ProductImage
        fields = [
            "id",
            "image_url",
            "sort_order",
            "is_primary",
            "alt_text",
        ]
        read_only_fields = ["id", "is_primary"]

    def get_is_primary(self, obj):
        """The first image (by sort_order) is always primary."""
        return obj.is_primary

    def validate(self, data):
        """Validate image data."""
        # Ensure sort_order is non-negative
        if "sort_order" in data and data["sort_order"] < 0:
            raise serializers.ValidationError(
                {"sort_order": "Sort order must be non-negative"}
            )
        return data


MAX_REVIEW_IMAGES = 5


class ReviewImageSerializer(serializers.ModelSerializer):
    """Read/write nested image for reviews (URL already uploaded to R2)."""

    class Meta:
        model = ReviewImage
        fields = ["id", "image_url", "sort_order", "alt_text"]
        read_only_fields = ["id"]


def _normalize_review_images_payload(images_data):
    """Accept list of URLs or ``{image_url, sort_order?, alt_text?}`` dicts."""
    if images_data is None:
        return []
    if not isinstance(images_data, list):
        raise serializers.ValidationError("Images must be a list of URLs or objects.")
    if len(images_data) > MAX_REVIEW_IMAGES:
        raise serializers.ValidationError(
            f"You can attach at most {MAX_REVIEW_IMAGES} photos."
        )

    normalized = []
    for i, item in enumerate(images_data):
        if isinstance(item, str):
            url = item.strip()
            if not url:
                continue
            normalized.append({"image_url": url, "sort_order": i, "alt_text": ""})
            continue
        if isinstance(item, dict):
            url = (item.get("image_url") or "").strip()
            if not url:
                continue
            sort_order = item.get("sort_order", i)
            try:
                sort_order = int(sort_order)
            except (TypeError, ValueError):
                sort_order = i
            if sort_order < 0:
                raise serializers.ValidationError("Sort order must be non-negative.")
            alt_text = item.get("alt_text") or ""
            if not isinstance(alt_text, str):
                alt_text = str(alt_text)
            normalized.append(
                {
                    "image_url": url[:500],
                    "sort_order": sort_order,
                    "alt_text": alt_text[:255],
                }
            )
            continue
        raise serializers.ValidationError(
            "Each image must be a URL string or an object with image_url."
        )
    return normalized


def _create_review_images(review, images_data):
    for img in images_data:
        ReviewImage.objects.create(review=review, **img)


def _replace_review_images(review, images_data):
    """
    Sync review photos with the payload.

    Photos whose URL is removed are deleted (and cleaned from R2).
    Photos that remain keep their R2 object — only metadata / order is updated.
    """
    existing_by_url = {img.image_url: img for img in review.images.all()}
    new_url_set = {img["image_url"] for img in images_data}

    for url, img in list(existing_by_url.items()):
        if url not in new_url_set:
            img.delete()
            del existing_by_url[url]

    seen_urls: set[str] = set()
    for img_data in images_data:
        url = img_data["image_url"]
        if url in seen_urls:
            continue
        seen_urls.add(url)

        current = existing_by_url.get(url)
        if current is not None:
            update_fields = []
            if current.sort_order != img_data["sort_order"]:
                current.sort_order = img_data["sort_order"]
                update_fields.append("sort_order")
            alt = img_data.get("alt_text") or ""
            if (current.alt_text or "") != alt:
                current.alt_text = alt
                update_fields.append("alt_text")
            if update_fields:
                update_fields.append("updated_at")
                current.save(update_fields=update_fields)
        else:
            ReviewImage.objects.create(review=review, **img_data)


# ── Shared helpers ────────────────────────────────────────────────────────────

def _get_safe_display_name(user) -> str:
    """
    Build a privacy-safe public display name from a CustomUser instance.

    Priority:
      1. ``first_name`` — shown exactly as stored (e.g. "Yuliia", "Ruslan").
      2. First word of ``name`` (legacy combined field) — avoids exposing surname.
      3. Fallback: "Verified Customer".

    Intentionally never falls back to email or username so that no PII leaks
    through public review endpoints.
    """
    if not user:
        return "Verified Customer"

    first = getattr(user, "first_name", None)
    if first and first.strip():
        return first.strip()

    legacy = getattr(user, "name", None)
    if legacy and legacy.strip():
        return legacy.strip().split()[0]

    return "Verified Customer"


def _family_product_ids(product) -> list[int]:
    """Ids of every product on the same card (just the product itself when single)."""
    if not product.family_id:
        return [product.id]
    return list(
        Product.objects.filter(family_id=product.family_id).values_list("id", flat=True)
    )


def _get_verified_purchase(user, product) -> bool:
    """
    Return True if ``user`` has a paid order containing ``product`` — or any other
    version (filling / size / frozen / ready) on the same card, since reviews are
    shown for the whole card.
    """
    if not user or not product:
        return False
    return OrderItem.objects.filter(
        order__customer=user,
        order__status__in=SOLD_ORDER_STATUSES,
    ).filter(
        Q(product_id__in=_family_product_ids(product)) | Q(item_name=product.name)
    ).exists()


def verified_review_ids(reviews) -> set[int]:
    """
    Ids of ``reviews`` whose author bought the reviewed dish (any version on its card,
    or an order line with the same name) in a paid order — in a constant number of
    queries, where :func:`_get_verified_purchase` costs two per review.
    """
    rows = [r for r in reviews if r.user_id and r.product_id and r.product is not None]
    if not rows:
        return set()

    family_ids = {r.product.family_id for r in rows if r.product.family_id}
    members: dict[int, set[int]] = {}
    if family_ids:
        for pid, fid in Product.objects.filter(family_id__in=family_ids).values_list(
            "id", "family_id"
        ):
            members.setdefault(fid, set()).add(pid)

    def card_ids(product) -> set[int]:
        return members.get(product.family_id, {product.id}) if product.family_id else {product.id}

    wanted_products = {pid for r in rows for pid in card_ids(r.product)}
    wanted_names = {r.product.name for r in rows}
    lines = OrderItem.objects.filter(
        order__customer_id__in={r.user_id for r in rows},
        order__status__in=SOLD_ORDER_STATUSES,
    ).filter(Q(product_id__in=wanted_products) | Q(item_name__in=wanted_names))

    bought: dict[int, set[int]] = {}
    named: dict[int, set[str]] = {}
    for user_id, product_id, item_name in lines.values_list(
        "order__customer_id", "product_id", "item_name"
    ):
        if product_id:
            bought.setdefault(user_id, set()).add(product_id)
        if item_name:
            named.setdefault(user_id, set()).add(item_name)

    return {
        r.id
        for r in rows
        if bought.get(r.user_id, set()) & card_ids(r.product)
        or r.product.name in named.get(r.user_id, set())
    }


# ── Public display serializer ──────────────────────────────────────────────

class ReviewPublicSerializer(serializers.ModelSerializer):
    """
    Read-only serializer for displaying reviews on public pages.

    Privacy rules:
    - ``user_name`` uses first name only (or "Verified Customer") — never email.
    - The raw ``user`` PK (integer) is excluded.
    - No ``is_approved`` / ``updated_at`` / internal flags exposed.

    Used by: GET /api/reviews/highlights/, GET /api/reviews/shop/,
             GET /api/products/{id}/reviews/
    """

    user_name = serializers.SerializerMethodField()
    product_name = serializers.SerializerMethodField()
    product_slug = serializers.SerializerMethodField()
    review_type = serializers.SerializerMethodField()
    is_verified_purchase = serializers.SerializerMethodField()
    option_label = serializers.SerializerMethodField()
    images = ReviewImageSerializer(many=True, read_only=True)

    def get_user_name(self, obj):
        return _get_safe_display_name(getattr(obj, "user", None))

    def _accessible_product(self, obj):
        """
        Return the related Product if it exists AND is still publicly accessible
        (``active=True``).  Returns ``None`` for shop reviews or deactivated products,
        so callers never expose a broken product link to the public.
        """
        if not obj.product_id:
            return None
        product = obj.product  # may be None if FK resolution fails (edge case)
        if product is None:
            return None
        # Suppress the link/name when the product is no longer active, but still
        # show the review with ``review_type="product"`` so the badge is correct.
        if not getattr(product, "active", True):
            return None
        return product

    def get_product_name(self, obj):
        product = self._accessible_product(obj)
        return product.name if product else None

    def get_product_slug(self, obj):
        product = self._accessible_product(obj)
        return slugify(product.name) if product else None

    def get_review_type(self, obj):
        # Use product_id (not the live FK) so the badge is correct even when the
        # product is deactivated or the FK resolution returns None.
        return "product" if obj.product_id else "shop"

    def get_option_label(self, obj):
        """Which version was reviewed, e.g. "Lamb · Frozen" (empty for single products)."""
        product = getattr(obj, "product", None) if obj.product_id else None
        if product is None or not product.family_id:
            return ""
        parts = [product.filling, product.size, product.get_storage_display()]
        return " · ".join(part for part in parts if part)

    def get_is_verified_purchase(self, obj):
        # List views pass the whole page's answer in ``context["verified_review_ids"]``
        # (see ``verified_review_ids``); a lone review falls back to a direct lookup.
        verified = self.context.get("verified_review_ids")
        if verified is not None:
            return obj.id in verified
        return _get_verified_purchase(getattr(obj, "user", None), getattr(obj, "product", None))

    class Meta:
        model = ProductReview
        fields = [
            "id",
            "rating", "title", "comment",
            "review_type",
            "product", "product_name", "product_slug", "option_label",
            "user_name",
            "created_at",
            "is_featured",
            "is_verified_purchase",
            "images",
        ]
        read_only_fields = [
            "id",
            "rating", "title", "comment",
            "review_type",
            "product", "product_name", "product_slug",
            "user_name",
            "created_at",
            "is_featured",
            "is_verified_purchase",
            "images",
        ]


# ── Write serializer for shop reviews ─────────────────────────────────────

class ShopReviewCreateSerializer(serializers.ModelSerializer):
    """
    Write-only serializer for creating a general shop review.

    Accepted fields (client-supplied):
    - ``rating``  required  — integer 1–5
    - ``title``   optional  — up to 120 characters
    - ``comment`` required  — must not be blank
    - ``images``  optional  — up to 5 photo URLs (already uploaded to R2)

    The view always calls ``serializer.save(product=None, user=request.user)``
    so neither ``product`` nor ``user`` can be injected by the client.

    After a successful save the view responds with ``ReviewPublicSerializer``
    so the client receives the full public representation.
    """

    images = serializers.ListField(required=False, allow_empty=True, write_only=True)

    def validate_rating(self, value):
        if value is None:
            raise serializers.ValidationError("Please select a rating.")
        return value

    def validate_comment(self, value):
        if not value or not value.strip():
            raise serializers.ValidationError("Please write a short review.")
        return value.strip()

    def validate_title(self, value):
        return value.strip() if value else value

    def validate_images(self, value):
        return _normalize_review_images_payload(value)

    def create(self, validated_data):
        images_data = validated_data.pop("images", [])
        review = ProductReview.objects.create(**validated_data)
        _create_review_images(review, images_data)
        return review

    class Meta:
        model = ProductReview
        fields = ["rating", "title", "comment", "images"]


# ── Admin serializer (for future API-based admin views) ────────────────────

class ReviewAdminSerializer(serializers.ModelSerializer):
    """
    Full-access serializer for staff/admin API views.

    Exposes fields that must NEVER appear in public endpoints:
    - ``user`` PK and ``user_email`` for identifying the reviewer
    - ``is_approved`` and ``is_featured`` as writable for moderation
    - ``updated_at`` for audit trail
    - ``images`` for multi-photo attach / replace
    """

    user_display = serializers.SerializerMethodField()
    user_email = serializers.SerializerMethodField()
    product_name = serializers.SerializerMethodField()
    product_slug = serializers.SerializerMethodField()
    review_type = serializers.SerializerMethodField()
    images = ReviewImageSerializer(many=True, required=False)

    def get_user_display(self, obj):
        user = getattr(obj, "user", None)
        if not user:
            return "Unknown"
        display = getattr(user, "get_display_name", None)
        if callable(display):
            result = display()
            if result:
                return result
        return getattr(user, "email", None) or "Unknown"

    def get_user_email(self, obj):
        user = getattr(obj, "user", None)
        return getattr(user, "email", None) if user else None

    def get_product_name(self, obj):
        return obj.product.name if (obj.product_id and obj.product) else None

    def get_product_slug(self, obj):
        return slugify(obj.product.name) if (obj.product_id and obj.product) else None

    def get_review_type(self, obj):
        return "product" if obj.product_id else "shop"

    def validate_images(self, value):
        # Nested serializer already validated; re-normalize for URL-string payloads
        return _normalize_review_images_payload(value)

    def update(self, instance, validated_data):
        images_data = validated_data.pop("images", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if images_data is not None:
            _replace_review_images(instance, images_data)
        return instance

    class Meta:
        model = ProductReview
        fields = [
            "id",
            "user", "user_display", "user_email",
            "product", "product_name", "product_slug", "review_type",
            "rating", "title", "comment",
            "is_approved", "is_featured",
            "created_at", "updated_at",
            "images",
        ]
        read_only_fields = [
            "id",
            "user", "user_display", "user_email",
            "product", "product_name", "product_slug", "review_type",
            "created_at", "updated_at",
        ]
        # is_approved and is_featured are writable for moderation


# ── Internal / legacy serializer ──────────────────────────────────────────

class ReviewSerializer(serializers.ModelSerializer):
    """
    Internal serializer kept for backward compatibility.

    Used by: ProductReviewListCreate (product review creation + display).

    Note: ``user_name`` in this serializer may fall back to email — do NOT
    use this on public endpoints.  Use ``ReviewPublicSerializer`` instead.
    """

    user_name = serializers.SerializerMethodField()
    is_verified_purchase = serializers.SerializerMethodField()
    product_name = serializers.SerializerMethodField()
    product_slug = serializers.SerializerMethodField()
    review_type = serializers.SerializerMethodField()
    images = serializers.ListField(required=False, allow_empty=True, write_only=True)

    def get_user_name(self, obj):
        # Internal use: safe fallback chain (email visible to authenticated user who left the review)
        return _get_safe_display_name(getattr(obj, "user", None))

    def get_is_verified_purchase(self, obj):
        return _get_verified_purchase(getattr(obj, "user", None), getattr(obj, "product", None))

    def get_product_name(self, obj):
        return obj.product.name if (obj.product_id and obj.product) else None

    def get_product_slug(self, obj):
        return slugify(obj.product.name) if (obj.product_id and obj.product) else None

    def get_review_type(self, obj):
        return "product" if obj.product_id else "shop"

    def validate_images(self, value):
        return _normalize_review_images_payload(value)

    def create(self, validated_data):
        images_data = validated_data.pop("images", [])
        review = ProductReview.objects.create(**validated_data)
        _create_review_images(review, images_data)
        return review

    class Meta:
        model = ProductReview
        fields = [
            "id", "user", "user_name",
            "product", "product_name", "product_slug", "review_type",
            "rating", "title", "comment",
            "is_approved", "is_featured",
            "created_at", "is_verified_purchase",
            "images",
        ]
        read_only_fields = [
            "id", "user", "user_name",
            "product", "product_name", "product_slug", "review_type",
            "is_approved", "is_featured",
            "created_at", "is_verified_purchase",
        ]


# Alias — keeps any remaining imports of ``ProductReviewSerializer`` working
ProductReviewSerializer = ReviewSerializer


class ProductSerializer(ProductImageValidationMixin, serializers.ModelSerializer):
    images = ProductImageSerializer(many=True, required=False)
    primary_image = serializers.SerializerMethodField()
    price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    categories = serializers.SerializerMethodField()
    # Computed from Jerky ProductCategory membership (not Product.promo_group DB field).
    promo_group = serializers.SerializerMethodField()
    promo = serializers.SerializerMethodField()
    storage_label = serializers.CharField(source="get_storage_display", read_only=True)
    family = serializers.SerializerMethodField()
    options = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "description",
            "base_price",
            "holiday_fee",
            "price",
            "categories",
            "images",
            "primary_image",
            "sold_quantity",
            "sold_orders_count",
            "promo_group",
            "promo",
            "storage",
            "storage_label",
            "ships_by_post",
            "available_for",
            "filling",
            "size",
            "family",
            "options",
        ]
        # ``family`` is part of a unique constraint on Product; without this DRF would
        # turn our read-only ``family`` field into a HiddenField and drop it from output.
        validators = []
        read_only_fields = [
            "id",
            "primary_image",
            "sold_quantity",
            "sold_orders_count",
            "promo_group",
            "promo",
            "family",
            "options",
        ]

    def _card(self, obj) -> dict:
        # ``family`` and ``options`` both read the card; build it once per product.
        memo = self.__dict__.setdefault("_card_memo", {})
        if obj.pk not in memo:
            from api.services.product_families import options_for_product

            memo[obj.pk] = options_for_product(obj)
        return memo[obj.pk]

    def get_family(self, obj):
        """Card info when this product shares its page with other versions, else null."""
        return self._card(obj).get("family")

    def get_options(self, obj):
        """Every active filling / size / storage choice on this card (empty if single)."""
        return self._card(obj).get("options", [])

    def get_categories(self, obj):
        """Return the product's own (leaf) category names."""
        categories = sorted(obj.categories.all(), key=lambda cat: cat.name)
        return [cat.name for cat in categories]

    def get_promo(self, obj):
        """Promotion descriptor for the product detail page (null when none applies)."""
        from api.services.promotions import promo_payload_for_product

        return promo_payload_for_product(obj)

    def get_promo_group(self, obj):
        """
        Promo slug when eligible via the Jerky ProductCategory, else empty string.

        Kept for guest-cart / cache clients that still key off ``promo_group``;
        eligibility itself ignores the unused DB column of the same name.
        """
        from api.services.promotions import promo_definition_for_product

        definition = promo_definition_for_product(obj)
        return definition.group if definition else ""

    # def get_stock_quantity(self, obj):
    #     stock = Stock.objects.filter(product=obj).first()
    #     return stock.quantity if stock else 0

    def get_primary_image(self, obj):
        """Get the primary image URL for list views."""
        return obj.get_primary_image()

    def validate_price(self, value):
        """Ensure price is positive."""
        if value < 0:
            raise serializers.ValidationError("Price must be non-negative")
        return value

    @transaction.atomic
    def create(self, validated_data):
        """Create product with images."""
        images_data = validated_data.pop("images", [])
        product = Product.objects.create(**validated_data)

        # Create images with proper ordering
        for idx, image_data in enumerate(images_data):
            # If sort_order not provided, use index
            if "sort_order" not in image_data:
                image_data["sort_order"] = idx
            ProductImage.objects.create(product=product, **image_data)

        return product

    @transaction.atomic
    def update(self, instance, validated_data):
        """Update product and replace images. Old images are deleted from R2 automatically."""
        images_data = validated_data.pop("images", None)

        # Update basic product fields
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        # Replace images if provided
        if images_data is not None:
            # Delete existing images (will also delete from R2 via model's delete method)
            instance.images.all().delete()

            # Create new images
            for idx, image_data in enumerate(images_data):
                # If sort_order not provided, use index
                if "sort_order" not in image_data:
                    image_data["sort_order"] = idx
                ProductImage.objects.create(product=instance, **image_data)

        return instance


class ProductListSerializer(serializers.ModelSerializer):
    """Serializer for product list view - returns primary image and all images for carousel."""

    primary_image = serializers.SerializerMethodField()
    images = serializers.SerializerMethodField()
    categories = serializers.SerializerMethodField()
    # Computed from Jerky ProductCategory membership (not Product.promo_group DB field).
    promo_group = serializers.SerializerMethodField()
    promo = serializers.SerializerMethodField()
    storage_label = serializers.CharField(source="get_storage_display", read_only=True)
    family = serializers.SerializerMethodField()
    options = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "description",
            "price",
            "categories",
            "primary_image",
            "images",
            "sold_quantity",
            "sold_orders_count",
            # Needed so the client-side (guest) cart can mirror the promo maths.
            "promo_group",
            "promo",
            "storage",
            "storage_label",
            # Cart decides post vs courier delivery from this.
            "ships_by_post",
            # Order types the product can be ordered for (festive label).
            "available_for",
            "filling",
            "size",
            "family",
            "options",
        ]
        validators = []  # see ProductSerializer: keeps ``family`` a normal output field

    def _card(self, obj) -> dict:
        """List view passes a page-wide map in context (constant queries)."""
        options_map = self.context.get("options_map")
        if options_map is not None:
            return options_map.get(obj.id, {})
        from api.services.product_families import options_for_product

        return options_for_product(obj)

    def get_family(self, obj):
        return self._card(obj).get("family")

    def get_options(self, obj):
        return self._card(obj).get("options", [])

    def get_primary_image(self, obj):
        """Get only the primary image URL."""
        return obj.get_primary_image()

    def get_images(self, obj):
        """Get all image URLs for carousel."""
        return [
            img.image_url for img in obj.images.all()[:5]
        ]  # Limit to 5 images for performance

    def get_categories(self, obj):
        """Return the product's own (leaf) category names."""
        categories = sorted(obj.categories.all(), key=lambda cat: cat.name)
        return [cat.name for cat in categories]

    def get_promo(self, obj):
        from api.services.promotions import promo_payload_for_product

        return promo_payload_for_product(obj)

    def get_promo_group(self, obj):
        from api.services.promotions import promo_definition_for_product

        definition = promo_definition_for_product(obj)
        return definition.group if definition else ""


class OrderItemSerializer(serializers.ModelSerializer):
    product_name = serializers.SerializerMethodField()
    product_price = serializers.SerializerMethodField()
    total_price = serializers.SerializerMethodField()
    promo_discount = serializers.SerializerMethodField()
    net_total_price = serializers.SerializerMethodField()

    class Meta:
        model = OrderItem
        fields = [
            "id",
            "product",
            "product_name",
            "product_price",
            "quantity",
            "total_price",
            "free_quantity",
            "promo_discount",
            "net_total_price",
        ]
        read_only_fields = [
            "id",
            "product_name",
            "product_price",
            "total_price",
            # Free units are attributed by the promo calculator at checkout.
            "free_quantity",
            "promo_discount",
            "net_total_price",
        ]

    def get_product_name(self, obj):
        """Return stored item name if product is deleted, otherwise current product name."""
        if obj.item_name:
            return obj.item_name
        return obj.product.name if obj.product else "Deleted product"

    def get_product_price(self, obj):
        """Return price at order time (item_price) when set, else current product price."""
        if obj.item_price is not None:
            return obj.item_price
        return obj.product.price if obj.product else Decimal("0.00")

    def get_total_price(self, obj):
        """Use the model's get_total_price method which handles deleted products."""
        total = obj.get_total_price()
        return total if total != "" else Decimal("0.00")

    def get_promo_discount(self, obj):
        """Value of the promotion free units on this line (0.00 when none)."""
        return obj.get_promo_discount()

    def get_net_total_price(self, obj):
        """Line total after the promotion (``total_price`` stays gross)."""
        total = obj.get_net_total_price()
        return total if total != "" else Decimal("0.00")

    def validate_quantity(self, value):
        if value <= 0:
            raise serializers.ValidationError("Quantity must be greater than 0")
        return value

    def validate(self, data):
        # Do not perform blocking validations at serializer-level
        return data


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, required=True)
    customer_name = serializers.SerializerMethodField()
    total_price = serializers.SerializerMethodField()
    total_items = serializers.SerializerMethodField()
    total_weight = serializers.SerializerMethodField()
    shipping_method_id = serializers.IntegerField(
        source="shipping_details.shipping_method_id",
        allow_null=True,
        required=False,
    )
    shipping_tracking_number = serializers.CharField(
        source="shipping_details.shipping_tracking_number",
        allow_blank=True,
        allow_null=True,
        required=False,
        read_only=True,
    )
    shipping_tracking_url = serializers.URLField(
        source="shipping_details.shipping_tracking_url",
        allow_null=True,
        required=False,
        read_only=True,
    )
    shipping_label_url = serializers.URLField(
        source="shipping_details.provider_label_url",
        allow_null=True,
        required=False,
        read_only=True,
    )
    # Match :class:`shipping.models.Shipment.sendcloud_parcel_id` (BigIntegerField).
    sendcloud_parcel_id = serializers.IntegerField(
        source="shipping_details.sendcloud_parcel_id",
        allow_null=True,
        required=False,
        read_only=True,
        max_value=9223372036854775807,
        min_value=-9223372036854775808,
    )
    shipment_status = serializers.CharField(
        source="shipping_details.status",
        read_only=True,
    )
    promo_label = serializers.SerializerMethodField()
    promo_free_units = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            "id",
            "delivery_date_order_id",
            "customer",
            "customer_name",
            "notes",
            "delivery_date",
            "is_home_delivery",
            "delivery_fee_manual",
            "delivery_fee",
            "discount",
            "promo_discount",
            "promo_label",
            "promo_free_units",
            "status",
            "created_at",
            "total_price",
            "total_items",
            "total_weight",
            "items",
            # Shipping fields
            "shipping_method_id",
            "shipping_tracking_number",
            "shipping_tracking_url",
            "shipping_label_url",
            "sendcloud_parcel_id",
            "shipment_status",
        ]
        read_only_fields = [
            "id",
            "delivery_date_order_id",
            "customer_name",
            "created_at",
            "total_price",
            "total_items",
            # Promo money is derived server-side at checkout, never client-supplied.
            "promo_discount",
            "promo_label",
            "promo_free_units",
            # Shipping tracking fields are read-only (set by backend)
            "shipping_tracking_number",
            "shipping_tracking_url",
            "shipping_label_url",
            "sendcloud_parcel_id",
            "shipment_status",
        ]

    def validate(self, data):
        """Basic validation only; duplicate-prevention removed."""
        return data

    def get_customer_name(self, obj):
        if obj.customer:
            return obj.customer.get_display_name()
        return None

    def get_total_price(self, obj):
        return obj.total_price

    def get_total_items(self, obj):
        return obj.total_items

    def get_total_weight(self, obj):
        return str(obj.total_weight)

    def get_promo_label(self, obj):
        return obj.promo_label

    def get_promo_free_units(self, obj):
        return obj.promo_free_units

    def validate_delivery_date(self, value):
        # Allow past dates; business logic can handle downstream
        return value

    def validate_items(self, value):
        # Allow empty items list at serializer-level
        return value

    @transaction.atomic
    def create(self, validated_data):
        shipping_data = validated_data.pop("shipping_details", {})
        items_data = validated_data.pop("items")
        # Create order instance but delay finalizing delivery fields until items are known
        order = Order.objects.create(**validated_data)

        if shipping_data:
            Shipment.objects.create(
                order=order,
                status=Shipment.Status.DRAFT,
                **shipping_data,
            )
        else:
            Shipment.objects.get_or_create(
                order=order,
                defaults={"status": Shipment.Status.DRAFT},
            )

        # Persist items
        for item_data in items_data:
            OrderItem.objects.create(order=order, **item_data)

        # Compute delivery fields from provided items and save once if needed
        if not order.delivery_fee_manual:
            is_home_delivery, delivery_fee = (
                order.calculate_delivery_fee_and_home_status_from_items(items_data)
            )
            if (
                order.is_home_delivery != is_home_delivery
                or order.delivery_fee != delivery_fee
            ):
                order.is_home_delivery = is_home_delivery
                order.delivery_fee = delivery_fee
                order.save(update_fields=["is_home_delivery", "delivery_fee"])

        return order

    @transaction.atomic
    def update(self, instance, validated_data):
        items_data = validated_data.pop("items", None)
        shipping_data = validated_data.pop("shipping_details", None)

        # Update basic fields
        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        # If items provided, replace them
        if items_data is not None:
            instance.items.all().delete()
            for item_data in items_data:
                OrderItem.objects.create(order=instance, **item_data)

        # Compute delivery fields from current or provided items, then save once
        if not instance.delivery_fee_manual:
            if items_data is not None:
                compute_source = items_data
            else:
                compute_source = []
                for i in instance.items.select_related("product").prefetch_related(
                    "product__categories"
                ):
                    row = {"product": i.product, "quantity": i.quantity}
                    tp = i.get_total_price()
                    if tp != "":
                        row["line_total"] = tp
                    compute_source.append(row)

            is_home_delivery, delivery_fee = (
                instance.calculate_delivery_fee_and_home_status_from_items(
                    compute_source
                )
            )
            if (
                instance.is_home_delivery != is_home_delivery
                or instance.delivery_fee != delivery_fee
            ):
                instance.is_home_delivery = is_home_delivery
                instance.delivery_fee = delivery_fee

        instance.save()

        Shipment.objects.get_or_create(
            order=instance,
            defaults={"status": Shipment.Status.DRAFT},
        )

        if shipping_data is not None:
            details = getattr(instance, "shipping_details", None)
            if details:
                for key, value in shipping_data.items():
                    setattr(details, key, value)
                details.save()
            else:
                Shipment.objects.create(
                    order=instance,
                    status=Shipment.Status.DRAFT,
                    **shipping_data,
                )
        return instance


class WishlistItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    product_price = serializers.DecimalField(
        source="product.price",
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0"),
        read_only=True,
    )
    product_description = serializers.CharField(
        source="product.description", read_only=True
    )
    product_categories = serializers.SerializerMethodField()

    class Meta:
        model = WishlistItem
        fields = [
            "id",
            "product",
            "product_name",
            "product_price",
            "product_description",
            "product_categories",
            "added_date",
        ]
        read_only_fields = ["id", "added_date"]

    def get_product_categories(self, obj):
        """Return the product's own (leaf) category names."""
        return [cat.name for cat in obj.product.categories.all().order_by("name")]


class WishlistSerializer(serializers.ModelSerializer):
    items = WishlistItemSerializer(many=True, read_only=True)
    total_items = serializers.SerializerMethodField()

    class Meta:
        model = Wishlist
        fields = [
            "id",
            "items",
            "total_items",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def get_total_items(self, obj):
        return obj.total_items


class CartItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    product_price = serializers.DecimalField(
        source="product.price",
        max_digits=10,
        decimal_places=2,
        read_only=True,
    )
    product_image_url = serializers.SerializerMethodField()
    total_price = serializers.SerializerMethodField()
    free_quantity = serializers.SerializerMethodField()
    promo_discount = serializers.SerializerMethodField()

    class Meta:
        model = CartItem
        fields = [
            "id",
            "product",
            "product_name",
            "product_price",
            "product_image_url",
            "quantity",
            "total_price",
            "free_quantity",
            "promo_discount",
            "added_date",
        ]
        read_only_fields = [
            "id",
            "added_date",
            "total_price",
            "free_quantity",
            "promo_discount",
        ]

    def get_product_image_url(self, obj):
        # Return the image URL if exists
        if hasattr(obj.product, "image") and obj.product.image:
            return obj.product.image.url
        return None

    def get_total_price(self, obj):
        return str(obj.get_total_price())

    def get_free_quantity(self, obj):
        """Units on this line currently free thanks to the cart-wide promotion."""
        from api.services.promotions import promo_result_for_cart

        promo = promo_result_for_cart(obj.cart)
        return str(promo.free_quantity_for_product(obj.product_id))

    def get_promo_discount(self, obj):
        """Value of this line's free units (cheapest eligible units are the free ones)."""
        from api.services.promotions import promo_result_for_cart

        promo = promo_result_for_cart(obj.cart)
        return str(promo.discount_for_product(obj.product_id))


class CartSerializer(serializers.ModelSerializer):
    items = CartItemSerializer(many=True, read_only=True)
    total_price = serializers.SerializerMethodField()
    sum_price = serializers.SerializerMethodField()
    total_items = serializers.SerializerMethodField()
    total_weight = serializers.SerializerMethodField()
    promo_discount = serializers.SerializerMethodField()
    promo_free_units = serializers.SerializerMethodField()
    promo_eligible_quantity = serializers.SerializerMethodField()
    promo_units_to_next_free = serializers.SerializerMethodField()
    promo_label = serializers.SerializerMethodField()
    holiday_event = serializers.SerializerMethodField()
    holiday_event_open = serializers.SerializerMethodField()
    holiday_fee_percent = serializers.SerializerMethodField()
    holiday_fee_amount = serializers.SerializerMethodField()
    unavailable_items = serializers.SerializerMethodField()

    class Meta:
        model = Cart
        fields = [
            "id",
            "items",
            "notes",
            "delivery_date",
            "is_home_delivery",
            "holiday_event",
            "holiday_event_open",
            "unavailable_items",
            "holiday_fee_percent",
            "holiday_fee_amount",
            "delivery_fee",
            "discount",
            "sum_price",
            "total_price",
            "total_items",
            "total_weight",
            "promo_discount",
            "promo_free_units",
            "promo_eligible_quantity",
            "promo_units_to_next_free",
            "promo_label",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def _promo(self, obj):
        from api.services.promotions import promo_result_for_cart

        return promo_result_for_cart(obj)

    def get_total_price(self, obj):
        return str(obj.total_price)

    def get_sum_price(self, obj):
        return str(obj.sum_price)

    def get_total_items(self, obj):
        return float(obj.total_items)

    def get_total_weight(self, obj):
        return str(obj.total_weight)

    def get_promo_discount(self, obj):
        """Automatic promotion discount already reflected in ``total_price``."""
        return str(self._promo(obj).discount)

    def get_promo_free_units(self, obj):
        return self._promo(obj).free_units

    def get_promo_eligible_quantity(self, obj):
        """Whole units in the cart that count towards the promotion."""
        return self._promo(obj).eligible_quantity

    def get_promo_units_to_next_free(self, obj):
        """Units still needed to earn the next free one (nudge copy in the cart)."""
        return self._promo(obj).units_to_next_free

    def get_promo_label(self, obj):
        """Promotion name, or '' when the cart has not earned anything yet."""
        promo = self._promo(obj)
        return promo.label if promo.applies else ""

    def get_holiday_event(self, obj):
        from api.services.holidays import serialize_holiday_event

        return serialize_holiday_event(obj.holiday_event)

    def get_holiday_event_open(self, obj):
        """False when the chosen holiday was switched off (checkout will refuse it)."""
        event = obj.holiday_event
        return bool(event and event.is_open())

    def get_unavailable_items(self, obj):
        """Lines the basket's order type no longer allows (checkout will refuse them)."""
        from api.services.holidays import cart_unavailable_items, unavailable_items_payload

        return unavailable_items_payload(cart_unavailable_items(obj))

    def get_holiday_fee_percent(self, obj):
        return str(obj.holiday_fee_percent)

    def get_holiday_fee_amount(self, obj):
        """Holiday rate in money, already included in ``total_price``."""
        return str(Decimal(str(obj.holiday_fee_amount)).quantize(Decimal("0.01")))


class OrderItemSerializer(serializers.ModelSerializer):
    product_name = serializers.SerializerMethodField()
    product_price = serializers.SerializerMethodField()
    product_image_url = serializers.SerializerMethodField()
    total_price = serializers.SerializerMethodField()
    promo_discount = serializers.SerializerMethodField()
    net_total_price = serializers.SerializerMethodField()

    class Meta:
        model = OrderItem
        fields = [
            "id",
            "product",
            "product_name",
            "product_price",
            "product_image_url",
            "quantity",
            "total_price",
            "free_quantity",
            "promo_discount",
            "net_total_price",
        ]
        read_only_fields = [
            "id",
            "total_price",
            "free_quantity",
            "promo_discount",
            "net_total_price",
        ]

    def get_product_name(self, obj):
        """Return stored item name if product is deleted, otherwise current product name."""
        if obj.item_name:
            return obj.item_name
        return obj.product.name if obj.product else "Deleted product"

    def get_product_price(self, obj):
        """Return price at order time (item_price) when set, else current product price."""
        if obj.item_price is not None:
            return obj.item_price
        return obj.product.price if obj.product else Decimal("0.00")

    def get_product_image_url(self, obj):
        # Return the image URL if exists
        if obj.product and hasattr(obj.product, "images"):
            first_image = obj.product.images.first()
            return first_image.image_url if first_image else None
        return None

    def get_total_price(self, obj):
        """Use the model's get_total_price method which handles deleted products."""
        return str(obj.get_total_price())

    def get_promo_discount(self, obj):
        """Value of the promotion free units on this line (0.00 when none)."""
        return str(obj.get_promo_discount())

    def get_net_total_price(self, obj):
        """Line total after the promotion (``total_price`` stays gross)."""
        return str(obj.get_net_total_price())


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    total_price = serializers.SerializerMethodField()
    sum_price = serializers.SerializerMethodField()
    total_items = serializers.SerializerMethodField()
    customer_name = serializers.SerializerMethodField()
    customer_first_name = serializers.SerializerMethodField()
    customer_surname = serializers.SerializerMethodField()
    customer_phone = serializers.SerializerMethodField()
    customer_address = serializers.SerializerMethodField()
    invoice_link = serializers.SerializerMethodField()
    address = AddressSerializer(read_only=True)
    billing_address = serializers.SerializerMethodField()

    # --- Shipping / Sendcloud fields (read-only, sourced from shipping_details) ---
    shipping_method_id = serializers.SerializerMethodField()
    shipping_tracking_number = serializers.SerializerMethodField()
    shipping_tracking_url = serializers.SerializerMethodField()
    shipping_label_url = serializers.SerializerMethodField()
    shipping_carrier = serializers.SerializerMethodField()
    shipping_service_name = serializers.SerializerMethodField()
    sendcloud_parcel_id = serializers.SerializerMethodField()
    # Human-readable Sendcloud carrier status message (e.g. "In transit", "Delivered").
    shipment_status = serializers.SerializerMethodField()
    # Expected delivery date provided by the carrier via Sendcloud (ISO date string).
    expected_delivery_date = serializers.SerializerMethodField()
    # Datetime confirmed delivered via Sendcloud webhook.
    delivered_at = serializers.SerializerMethodField()
    # Customer-safe error hint when shipping has failed (blank when no issue).
    shipping_error_message = serializers.SerializerMethodField()
    # Automatic promotion frozen at checkout (already deducted from total_price).
    promo_label = serializers.SerializerMethodField()
    promo_free_units = serializers.SerializerMethodField()
    # Holiday occasion chosen at checkout; rate already included in total_price.
    holiday_event = serializers.SerializerMethodField()
    holiday_fee_amount = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            "id",
            "customer",
            "holiday_event",
            "holiday_fee",
            "holiday_fee_amount",
            "customer_name",
            "customer_first_name",
            "customer_surname",
            "customer_phone",
            "customer_address",
            "address",
            "billing_address",
            "bill_use_delivery_address",
            "notes",
            "delivery_date",
            "is_home_delivery",
            "delivery_fee",
            "discount",
            "promo_discount",
            "promo_label",
            "promo_free_units",
            "status",
            "created_at",
            "invoice_link",
            "payment_intent_id",
            "payment_status",
            "items",
            "sum_price",
            "total_price",
            "total_items",
            # Shipping fields
            "shipping_method_id",
            "shipping_tracking_number",
            "shipping_tracking_url",
            "shipping_label_url",
            "shipping_carrier",
            "shipping_service_name",
            "sendcloud_parcel_id",
            "shipment_status",
            "expected_delivery_date",
            "delivered_at",
            "shipping_error_message",
        ]
        read_only_fields = [
            "id",
            "created_at",
            "sum_price",
            "total_price",
            "total_items",
            "invoice_link",
            "billing_address",
            # Promo money is derived server-side at checkout, never client-supplied.
            "promo_discount",
            "promo_label",
            "promo_free_units",
            # Holiday rate is snapshotted server-side at checkout.
            "holiday_fee",
            "holiday_fee_amount",
        ]

    def _shipping(self, obj):
        """Return shipping_details or None (avoids repeated try/except)."""
        try:
            return obj.shipping_details
        except Exception:
            return None

    def get_holiday_event(self, obj):
        from api.services.holidays import serialize_holiday_event

        return serialize_holiday_event(obj.holiday_event)

    def get_holiday_fee_amount(self, obj):
        return str(Decimal(str(obj.holiday_fee_amount)).quantize(Decimal("0.01")))

    def get_sum_price(self, obj):
        return str(obj.sum_price)

    def get_total_price(self, obj):
        return str(obj.total_price)

    def get_total_items(self, obj):
        return float(obj.total_items)

    def get_promo_label(self, obj):
        """Promotion name for the summary row ('' when the order has no promo)."""
        return obj.promo_label

    def get_promo_free_units(self, obj):
        """Total free units across the order's lines (frozen at checkout)."""
        return obj.promo_free_units

    def get_customer_name(self, obj):
        if obj.customer:
            return obj.customer.get_display_name()
        return None

    def get_customer_first_name(self, obj):
        if obj.customer:
            return obj.customer.first_name
        return None

    def get_customer_surname(self, obj):
        if obj.customer:
            return obj.customer.surname
        return None

    def get_customer_phone(self, obj):
        if obj.customer and hasattr(obj.customer, "profile"):
            return obj.customer.profile.phone if obj.customer.profile else None
        return None

    def get_customer_address(self, obj):
        # Use order's address if it exists, otherwise fall back to customer's profile address
        if obj.address:
            address = obj.address
            return f"{address.address_line + ', ' if address.address_line else ''}{address.address_line2 + ', ' if address.address_line2 else ''}{address.city + ', ' if address.city else ''}{address.postal_code if address.postal_code else ''}"
        return obj.customer_address

    def get_billing_address(self, obj):
        return obj.billing_address_fields()

    def get_shipping_method_id(self, obj):
        s = self._shipping(obj)
        return s.shipping_method_id if s else None

    def get_shipping_tracking_number(self, obj):
        s = self._shipping(obj)
        if not s:
            return None
        tn = (s.shipping_tracking_number or "").strip()
        return tn or None

    def get_shipping_tracking_url(self, obj):
        s = self._shipping(obj)
        if not s:
            return None
        # Use the model helper which builds Royal Mail fallback URLs.
        url = s.get_tracking_url()
        return url or None

    def get_shipping_label_url(self, obj):
        s = self._shipping(obj)
        if not s:
            return None
        url = (s.provider_label_url or "").strip()
        return url or None

    def get_shipping_carrier(self, obj):
        s = self._shipping(obj)
        if not s:
            return None
        code = (s.carrier_code or "").strip()
        return code or None

    def get_shipping_service_name(self, obj):
        s = self._shipping(obj)
        if not s:
            return None
        inp = s.sendcloud_inputs or {}
        name = str(inp.get("shipping_method_full_name") or "").strip()
        return name or None

    def get_sendcloud_parcel_id(self, obj):
        s = self._shipping(obj)
        return s.sendcloud_parcel_id if s else None

    def get_shipment_status(self, obj):
        """
        Return the human-readable Sendcloud carrier status message
        (e.g. "In transit", "Delivered"). Falls back to None if unavailable.
        """
        s = self._shipping(obj)
        if not s:
            return None
        msg = (s.sendcloud_carrier_status_message or "").strip()
        return msg or None

    def get_expected_delivery_date(self, obj):
        """ISO date string (YYYY-MM-DD) if Sendcloud provided an estimated delivery date."""
        s = self._shipping(obj)
        if not s or not s.expected_delivery_date:
            return None
        return s.expected_delivery_date.isoformat()

    def get_delivered_at(self, obj):
        """ISO datetime string when delivery was confirmed via Sendcloud webhook."""
        s = self._shipping(obj)
        if not s or not s.delivered_at:
            return None
        return s.delivered_at.isoformat()

    def get_shipping_error_message(self, obj):
        """
        Customer-safe shipping error hint. Only exposed when shipping has
        visibly failed; internal technical errors are not forwarded.
        """
        from shipping.models import Shipment as _Shipment

        s = self._shipping(obj)
        if not s:
            return None
        if s.status in (
            _Shipment.Status.FAILED_RETRYABLE,
            _Shipment.Status.FAILED_FINAL,
        ):
            err = (s.last_error or "").strip()
            if err:
                return err[:512]
        return None

    def get_invoice_link(self, obj):
        """
        Return presigned URL for invoice PDF if available.
        Use the latest Invoice exclusively; legacy keys apply only without Invoice rows.
        """
        from billing.models import Invoice

        # Try to get invoice from Invoice model (preferred)
        try:
            invoice = obj.invoices.latest("created_at")
            if invoice and invoice.invoice_link:
                try:
                    return invoice.get_presigned_invoice_url(expires_in=3600)  # 1 hour expiry
                except Exception:
                    return None
            return None
        except Invoice.DoesNotExist:
            pass

        # Fallback to Order.invoice_link (backward compatibility)
        if obj.invoice_link:
            try:
                from backend.file_storage import file_url

                url = file_url(obj.invoice_link, expires_in=3600)
                return url
            except Exception:
                return None

        return None
