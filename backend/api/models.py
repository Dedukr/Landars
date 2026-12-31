import re
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from account.models import Address, BillingAddress, CustomUser
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import (
    MaxValueValidator,
    MinLengthValidator,
    MinValueValidator,
)
from django.db import models
from django.utils.text import slugify
from django.utils import timezone

from backend.file_storage import ImageReferenceField


# ProductCategory model
class ProductCategory(models.Model):
    """
    Flat leaf category. Top-tier grouping/navigation is handled entirely by
    :class:`CategoryGroup` membership — there is no parent/child tree here.
    """

    name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    # Customer translations of the English fields above (see the ``localization`` app).
    name_ru = models.CharField("Name (Russian)", max_length=255, blank=True, default="", db_default="")
    name_uk = models.CharField("Name (Ukrainian)", max_length=255, blank=True, default="", db_default="")
    description_ru = models.TextField("Description (Russian)", blank=True, default="", db_default="")
    description_uk = models.TextField("Description (Ukrainian)", blank=True, default="", db_default="")
    image_url = ImageReferenceField(
        max_length=500,
        blank=True,
        null=True,
        help_text="Optional category image (single). Upload or replace via admin.",
    )
    sold_quantity = models.PositiveIntegerField(
        default=0,
        db_index=True,
        help_text=(
            "Total units sold across products in this category "
            "(sum of order line quantities in paid/ready/issued orders)."
        ),
    )

    class Meta:
        verbose_name_plural = "Product Categories"
        ordering = ["name"]

    def __str__(self):
        return self.name

    def get_category_details(self):
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "image_url": self.image_url,
            "sold_quantity": int(self.sold_quantity or 0),
        }

    def get_products(self):
        """Get all products in this category."""
        return Product.objects.filter(categories__name=self.name, active=True)

    def get_product_count(self):
        """Get the count of products in this category."""
        return self.get_products().count()

    def get_product_list(self):
        """Get a list of products in this category."""
        return [product.get_product_details() for product in self.get_products()]


class CategoryGroup(models.Model):
    """Groups multiple product categories for navigation or merchandising."""

    name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    name_ru = models.CharField("Name (Russian)", max_length=255, blank=True, default="", db_default="")
    name_uk = models.CharField("Name (Ukrainian)", max_length=255, blank=True, default="", db_default="")
    description_ru = models.TextField("Description (Russian)", blank=True, default="", db_default="")
    description_uk = models.TextField("Description (Ukrainian)", blank=True, default="", db_default="")
    image_url = ImageReferenceField(
        max_length=500,
        blank=True,
        null=True,
        help_text="Optional group image (single). Upload or replace via admin.",
    )
    categories = models.ManyToManyField(
        ProductCategory,
        related_name="category_groups",
        blank=True,
        verbose_name="Child categories",
    )
    storage_filter = models.CharField(
        max_length=16,
        blank=True,
        default="",
        choices=[("frozen", "Frozen"), ("ready", "Fresh")],
        help_text=(
            "Optional. When set, this group is a storefront shortcut tile (e.g. 'Frozen') "
            "that lists every product with this storage type instead of its child "
            "categories. Leave child categories empty for such groups."
        ),
    )
    ships_by_post = models.BooleanField(
        default=False,
        help_text=(
            "Optional. When ticked, this group is a storefront shortcut tile "
            "(e.g. 'Delivery by post') that lists every product that can be sent by post "
            "instead of its child categories. Leave child categories empty for such groups."
        ),
    )

    class Meta:
        verbose_name = "Category group"
        verbose_name_plural = "Category groups"
        ordering = ["name"]

    def __str__(self):
        return self.name


# ProductImage model
class ProductImage(models.Model):
    product = models.ForeignKey(
        "Product", related_name="images", on_delete=models.CASCADE
    )
    image_url = ImageReferenceField(max_length=500)
    sort_order = models.PositiveIntegerField(default=0)
    alt_text = models.CharField(max_length=255, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Product Images"
        ordering = ["sort_order", "created_at"]
        indexes = [
            models.Index(fields=["product", "sort_order"]),
        ]

    def __str__(self):
        primary_text = " (Primary)" if self.sort_order == 0 else ""
        return f"{self.product.name} - Image {self.sort_order}{primary_text}"

    @property
    def is_primary(self):
        """The first image (sort_order=0 or lowest) is always the primary image."""
        first_image = self.product.images.first()
        return first_image and first_image.id == self.id

    def delete(self, *args, **kwargs):
        """
        Override delete to also remove the image from R2 storage.
        """
        if self.image_url:
            try:
                from .r2_storage import delete_image_from_r2, object_key_from_public_url

                object_key = object_key_from_public_url(self.image_url)
                if object_key:
                    deleted = delete_image_from_r2(object_key)
                    if deleted:
                        print(f"Successfully deleted image from R2: {object_key}")
                    else:
                        print(f"Failed to delete image from R2: {object_key}")
            except Exception as e:
                # Don't fail the delete operation if R2 deletion fails
                print(f"Error deleting image from R2: {e}")

        # Call the parent delete method
        super().delete(*args, **kwargs)


class PromoGroup(models.TextChoices):
    """Automatic multi-buy promotions a card / product can take part in."""

    JERKY_5_1 = "jerky_5_1", "Jerky 5+1 (buy 5 get 1 free)"


class ProductFamily(models.Model):
    """
    One storefront card / product page that groups several SKUs (``Product`` rows) of
    the same dish: different fillings, sizes and fresh / frozen versions.

    A family only groups and presents. Every sellable combination stays its own
    ``Product`` (own price, weight, VAT, photos, description, order history), and the
    cart, wishlist, orders, promotions, delivery and statistics keep working on SKUs.
    """

    name = models.CharField(
        max_length=255,
        help_text="Card / page title shown to customers, e.g. 'Pelmeni (Dumplings)'.",
    )
    description = models.TextField(
        blank=True,
        default="",
        help_text="Shared description, used when a product has none of its own.",
    )
    image_url = ImageReferenceField(
        max_length=500,
        blank=True,
        null=True,
        help_text="Fallback photo for versions that have no photo of their own.",
    )
    filling_label = models.CharField(
        max_length=40,
        default="Filling",
        help_text="Name of the main choice: Filling, Flavour, Meat, Cure, …",
    )
    size_label = models.CharField(
        max_length=40,
        default="Size",
        help_text="Name of the size choice (only shown when sizes differ).",
    )
    name_ru = models.CharField("Name (Russian)", max_length=255, blank=True, default="", db_default="")
    name_uk = models.CharField("Name (Ukrainian)", max_length=255, blank=True, default="", db_default="")
    description_ru = models.TextField("Description (Russian)", blank=True, default="", db_default="")
    description_uk = models.TextField("Description (Ukrainian)", blank=True, default="", db_default="")
    filling_label_ru = models.CharField("Filling label (Russian)", max_length=80, blank=True, default="", db_default="")
    filling_label_uk = models.CharField("Filling label (Ukrainian)", max_length=80, blank=True, default="", db_default="")
    size_label_ru = models.CharField("Size label (Russian)", max_length=80, blank=True, default="", db_default="")
    size_label_uk = models.CharField("Size label (Ukrainian)", max_length=80, blank=True, default="", db_default="")
    categories = models.ManyToManyField(
        ProductCategory,
        related_name="product_families",
        blank=True,
        help_text=(
            "Shelf(s) of the card. Normally exactly one; it is copied to every product "
            "in the card automatically."
        ),
    )
    frozen_categories = models.ManyToManyField(
        ProductCategory,
        related_name="frozen_product_families",
        blank=True,
        help_text=(
            "Shelf(s) for the card's frozen versions only. Empty = frozen versions sit on "
            "the card's shelf like the rest. The product page still shows every version."
        ),
    )
    promo_group = models.CharField(
        max_length=32,
        choices=PromoGroup.choices,
        blank=True,
        default="",
        help_text=(
            "Multi-buy promotion for the whole card (Jerky 5+1). Copied to every "
            "product in the card automatically."
        ),
    )
    default_product = models.ForeignKey(
        "Product",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Version shown first when no filter applies. Empty = best seller.",
    )
    sold_quantity = models.PositiveIntegerField(default=0, db_index=True, editable=False)
    sold_orders_count = models.PositiveIntegerField(default=0, editable=False)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        verbose_name = "Product"
        verbose_name_plural = "Products"
        ordering = ["name"]

    def __str__(self):
        return self.name

    def active_products(self):
        return self.products.filter(active=True)


# Product model
_SLUG_FILLER_WORDS = frozenset({"a", "an", "and", "in", "of", "the", "with"})


def _slug_words(text: str) -> list[str]:
    """Slug words of a text; punctuation separates words ("Potato(dumplings)")."""
    return [w for w in slugify(re.sub(r"[^\w\s-]", " ", text or "")).split("-") if w]


def _word_stem(word: str) -> str:
    """Crude singular form, so "cheesecakes" and "cheesecake" count as the same word."""
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


class Product(models.Model):
    PromoGroup = PromoGroup

    class Storage(models.TextChoices):
        """How the product is sold/kept. Drives the kitchen summary and storefront filter."""

        FROZEN = "frozen", "Frozen"
        # Not frozen: ready meals, bakery, cured meat, but also marinades to cook.
        READY = "ready", "Fresh"

    class AvailableFor(models.TextChoices):
        """
        Which order types the product can be ordered for. The order type is the cart's
        holiday event (none = a regular order), matched by the event's ``theme``, so the
        setting keeps working for every future Christmas / New Year event.
        """

        ALL = "all", "All orders (regular, Christmas and New Year)"
        REGULAR = "regular", "Regular orders only"
        CHRISTMAS = "christmas", "Christmas orders only"
        NEW_YEAR = "new_year", "New Year orders only"
        CHRISTMAS_NEW_YEAR = "christmas_new_year", "Christmas and New Year orders only"

    # What a regular (non-holiday) order can include: storefront listings, tiles, counts.
    REGULAR_ORDER_AVAILABILITY = (AvailableFor.ALL, AvailableFor.REGULAR)

    name = models.CharField(max_length=255)
    slug = models.SlugField(
        max_length=255,
        unique=True,
        null=True,
        blank=True,
        editable=False,
        help_text=(
            "Page address (/product/<slug>). Built from the name, filling, size and "
            "storage and updated when they change; old addresses keep redirecting."
        ),
    )
    description = models.TextField(blank=True, null=True)
    active = models.BooleanField(
        default=True,
        db_index=True,
        help_text="If disabled, the product is hidden from the storefront and API listings.",
    )
    available_for = models.CharField(
        max_length=20,
        choices=AvailableFor.choices,
        default=AvailableFor.REGULAR,
        help_text=(
            "Which orders can include this product. 'Regular orders only' hides it from "
            "Christmas / New Year orders. The festive options hide it from regular orders; "
            "it appears while that ordering is open (Holiday events) and the customer "
            "picks that order type."
        ),
    )
    categories = models.ManyToManyField(ProductCategory, related_name="products")
    storage = models.CharField(
        max_length=16,
        choices=Storage.choices,
        default=Storage.READY,
        db_index=True,
        help_text="Fresh or frozen. Shown as a badge and used for the kitchen summary.",
    )
    ships_by_post = models.BooleanField(
        default=False,
        db_index=True,
        help_text=(
            "Can be sent by post (Royal Mail). A basket made only of such products "
            "gets post delivery pricing."
        ),
    )
    family = models.ForeignKey(
        ProductFamily,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="products",
        help_text=(
            "Group this product with the other fillings / sizes / frozen and ready "
            "versions of the same dish. The shop shows one card for the whole family."
        ),
    )
    filling = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text="The choice within the family, e.g. 'Beef' or 'Potato & Fried Onion'.",
    )
    size = models.CharField(
        max_length=50,
        blank=True,
        default="",
        help_text="Size / pack within the family, e.g. 'Mini', '500 g'. Leave empty if none.",
    )
    # Customer translations of name / description / filling / size (``localization`` app).
    name_ru = models.CharField("Name (Russian)", max_length=255, blank=True, default="", db_default="")
    name_uk = models.CharField("Name (Ukrainian)", max_length=255, blank=True, default="", db_default="")
    description_ru = models.TextField("Description (Russian)", blank=True, default="", db_default="")
    description_uk = models.TextField("Description (Ukrainian)", blank=True, default="", db_default="")
    filling_ru = models.CharField("Filling (Russian)", max_length=150, blank=True, default="", db_default="")
    filling_uk = models.CharField("Filling (Ukrainian)", max_length=150, blank=True, default="", db_default="")
    size_ru = models.CharField("Size (Russian)", max_length=100, blank=True, default="", db_default="")
    size_uk = models.CharField("Size (Ukrainian)", max_length=100, blank=True, default="", db_default="")
    base_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
        help_text="Base price of the product",
    )
    holiday_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0)],
        help_text=(
            "Legacy: added to EVERY sale of this product. Keep at 0 — holiday "
            "orders get their rate from Holiday events instead."
        ),
    )
    vat = models.BooleanField(
        default=False,
        help_text="Check to apply 20% VAT, uncheck for 0% VAT",
    )
    weight = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=1,
        validators=[MinValueValidator(0)],
        help_text="Weight of the product",
    )
    created_at = models.DateTimeField(
        default=timezone.now,
        editable=False,
        db_index=True,
        help_text="When the product was first created (used for newest-first listings).",
    )
    sold_quantity = models.PositiveIntegerField(
        default=0,
        db_index=True,
        help_text="Total units sold (sum of order line quantities in paid/ready/issued orders).",
    )
    sold_orders_count = models.PositiveIntegerField(
        default=0,
        db_index=True,
        help_text="Distinct completed orders containing this product.",
    )
    promo_group = models.CharField(
        max_length=32,
        choices=PromoGroup.choices,
        blank=True,
        default="",
        db_index=True,
        help_text=(
            "Multi-buy promotion this product takes part in (Jerky 5+1). Products on a "
            "card take it from the card (set it on the product family)."
        ),
    )
    # image = models.ImageField(
    #     upload_to="products/", blank=True, null=True
    # )

    class Meta:
        verbose_name = "Product variation"
        verbose_name_plural = "Product variations"
        ordering = ["name"]
        indexes = [
            models.Index(fields=["name"]),
            models.Index(fields=["created_at"]),
            models.Index(fields=["active", "-created_at"]),
            models.Index(fields=["-sold_quantity", "id"]),
            models.Index(fields=["family", "active"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["family", "filling", "size", "storage"],
                condition=models.Q(family__isnull=False),
                name="unique_product_option_per_family",
            ),
        ]

    def __str__(self):
        return f"{self.name} · {self.get_storage_display()} · £{self.price} (#{self.pk})"

    def clean(self):
        super().clean()
        if not self.family_id:
            return
        twins = Product.objects.filter(
            family_id=self.family_id,
            filling=self.filling,
            size=self.size,
            storage=self.storage,
        )
        if self.pk:
            twins = twins.exclude(pk=self.pk)
        if twins.exists():
            raise ValidationError(
                "This family already has a product with the same filling, size and "
                "storage type. Change one of them."
            )

    def build_slug(self) -> str:
        """A unique, never purely numeric address built from the product's identity."""
        words = _slug_words(self.name)
        known = {_word_stem(w) for w in words}
        compact_name = "".join(words)
        for extra in (self.filling, self.size):
            extra_words = _slug_words(extra)
            if any(ch.isdigit() for ch in "".join(extra_words)):
                # "500 g" is already in "...500g"
                if "".join(extra_words) in compact_name:
                    continue
            # Add only what the name does not say yet ("Dumplings stuffed with Beef" +
            # filling "Beef" must not read "...-beef-beef").
            fresh = [
                w for w in extra_words
                if _word_stem(w) not in known and w not in _SLUG_FILLER_WORDS
            ]
            words.extend(fresh)
            known.update(_word_stem(w) for w in fresh)
        if self.storage == self.Storage.FROZEN:
            words.append("frozen")
        base = "-".join(w for w in words if w)[:240].strip("-") or "product"
        if base.isdigit():
            # ``/product/123`` must keep meaning "the product with id 123".
            base = f"product-{base}"
        candidate, n = base, 2
        others = Product.objects.exclude(pk=self.pk) if self.pk else Product.objects.all()
        while others.filter(slug=candidate).exists():
            candidate = f"{base}-{n}"
            n += 1
        return candidate

    def save(self, *args, **kwargs):
        """Keep the slug in step with name / filling / size / storage.

        When it changes, the old address goes to ``ProductSlugHistory`` so existing
        links keep opening the product (the page then redirects to the new address).
        """
        old_slug = self.slug
        new_slug = self.build_slug()
        if new_slug != old_slug:
            self.slug = new_slug
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = {*update_fields, "slug"}
        super().save(*args, **kwargs)
        if new_slug != old_slug:
            # An address in use again (renamed back, or taken over) is no redirect any more.
            ProductSlugHistory.objects.filter(slug=new_slug).delete()
            if old_slug:
                ProductSlugHistory.objects.update_or_create(
                    slug=old_slug, defaults={"product": self}
                )

    def has_options(self) -> bool:
        """True when this product shares its card with at least one other product."""
        if not self.family_id:
            return False
        return Product.objects.filter(family_id=self.family_id).exclude(pk=self.pk).exists()

    def _has_frozen_twin(self) -> bool:
        """A frozen product with the same filling and size exists in the family."""
        cached = getattr(self, "_frozen_twin_cache", None)
        if cached is None:
            cached = bool(
                self.family_id
                and Product.objects.filter(
                    family_id=self.family_id,
                    filling=self.filling,
                    size=self.size,
                    storage=self.Storage.FROZEN,
                )
                .exclude(pk=self.pk)
                .exists()
            )
            self._frozen_twin_cache = cached
        return cached

    @property
    def display_name(self) -> str:
        """
        Name for order lines, invoices, kitchen lists and notifications.

        Product names carry no "Frozen"/"Chilled" prefix, so the storage type is appended
        when it matters: always for frozen products, and for fresh products that
        also exist as a frozen version (same filling and size).
        """
        if self.storage == self.Storage.FROZEN:
            return f"{self.name} (Frozen)"
        if self._has_frozen_twin():
            return f"{self.name} ({self.Storage(self.storage).label})"
        return self.name

    def localized_display_name(self, language: str | None = None) -> str:
        """``display_name`` for customers: the translated name and storage note.

        English output is exactly ``display_name`` (staff documents keep using that).
        """
        from localization.content import current_language, storage_suffix, tr

        language = language or current_language()
        if language == "en":
            return self.display_name
        name = tr(self, "name", language)
        if self.storage == self.Storage.FROZEN or self._has_frozen_twin():
            return f"{name} ({storage_suffix(self.storage, language)})"
        return name

    @property
    def price(self):
        """Calculate final price as base_price + holiday_fee."""
        return self.base_price + self.holiday_fee

    @property
    def vat_percentage(self):
        """Return VAT percentage: 20% if VAT is checked, 0% otherwise."""
        return Decimal("0.2") if self.vat else Decimal("0")

    def get_categories(self):
        return [cat.name for cat in self.categories.all().order_by("name")]

    def get_product_details(self):
        primary_image = self.images.first()  # First image is always primary
        return {
            "id": self.id,
            "name": self.name,
            "categories": self.get_categories,
            "description": self.description,
            "base_price": str(self.base_price),
            "holiday_fee": str(self.holiday_fee),
            "price": str(self.price),
            "vat": self.vat_percentage,
            "primary_image": primary_image.image_url if primary_image else None,
        }

    def get_primary_image(self):
        """Get the primary image URL or None. The first image (by sort_order) is always primary."""
        # Use .all() so prefetched images are reused; .first() issues a separate query.
        images = list(self.images.all()[:1])
        return images[0].image_url if images else None

    # def get_product_stock(self):
    #     """Get the stock for this product."""
    #     try:
    #         stock = self.stock
    #         return stock.quantity
    #     except Stock.DoesNotExist:
    #         return 0


class ProductSlugHistory(models.Model):
    """An address a product used to have; it still opens the product (via a redirect)."""

    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="old_slugs"
    )
    slug = models.SlugField(max_length=255, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Old product address"
        verbose_name_plural = "Old product addresses"

    def __str__(self):
        return f"{self.slug} -> #{self.product_id}"


class ProductReview(models.Model):
    """
    Universal review model — works for both products and the general shop/business.

    - Product review: ``product`` FK is set (non-null).
    - Shop review:    ``product`` FK is null.

    The class is intentionally kept as ``ProductReview`` to preserve the existing
    database table (``api_productreview``) and all existing data.
    The ``Review`` alias below lets new code use the cleaner name.
    """

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="reviews",
        null=True,
        blank=True,
    )
    user = models.ForeignKey(
        CustomUser, on_delete=models.CASCADE, related_name="product_reviews"
    )
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    title = models.CharField(max_length=120, blank=True)
    comment = models.TextField(blank=True)
    is_approved = models.BooleanField(default=True)
    is_featured = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Review"
        verbose_name_plural = "Reviews"
        ordering = ["-created_at"]
        constraints = [
            # Enforce one general shop review per user
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(product__isnull=True),
                name="unique_shop_review_per_user",
            )
        ]

    @property
    def is_product_review(self) -> bool:
        return self.product_id is not None

    @property
    def is_shop_review(self) -> bool:
        return self.product_id is None

    def __str__(self):
        if self.product_id:
            product_name = self.product.name if self.product else f"product #{self.product_id}"
            return f"Review by {self.user} for {product_name} ({self.rating}★)"
        return f"Shop review by {self.user} ({self.rating}★)"


class ReviewImage(models.Model):
    """Photo attached to a product or shop review (CDN URL, or a local image in development)."""

    review = models.ForeignKey(
        ProductReview,
        related_name="images",
        on_delete=models.CASCADE,
    )
    image_url = ImageReferenceField(max_length=500)
    sort_order = models.PositiveIntegerField(default=0)
    alt_text = models.CharField(max_length=255, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Review Image"
        verbose_name_plural = "Review Images"
        ordering = ["sort_order", "created_at"]
        indexes = [
            models.Index(fields=["review", "sort_order"]),
        ]

    def __str__(self):
        return f"Review #{self.review_id} image {self.sort_order}"

    def delete_from_r2(self) -> None:
        """Best-effort remove of the CDN object. Safe to call multiple times."""
        if not self.image_url:
            return
        try:
            from .r2_storage import delete_image_from_r2, object_key_from_public_url

            object_key = object_key_from_public_url(self.image_url)
            if object_key:
                delete_image_from_r2(object_key)
        except Exception as e:
            # Don't fail the DB delete if R2 cleanup fails
            print(f"Error deleting review image from R2: {e}")


# Cleaner alias for new code — same underlying model & table
Review = ProductReview


# Stock model
# class Stock(models.Model):
#     product = models.OneToOneField(
#         Product, on_delete=models.CASCADE, related_name="stock"
#     )
#     quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0)

#     class Meta:
#         verbose_name_plural = "Stock"
#         ordering = ["product"]
#         # Ensure stocks are ordered by product name

#     def __str__(self):
#         return f"{self.product.name} - {self.quantity} in stock"

#     def is_in_stock(self):
#         """Check if the product is in stock."""
#         return self.quantity > 0

#     def reduce_stock(self, quantity):
#         """Reduce stock by a specified quantity."""
#         if quantity <= self.quantity:
#             self.quantity -= quantity
#             self.save()
#         else:
#             raise ValueError("Not enough stock available.")

#     def increase_stock(self, quantity):
#         """Increase stock by a specified quantity."""
#         self.quantity += quantity
#         self.save()


class HolidayEvent(models.Model):
    """
    A holiday customers can order for on the website (Christmas, New Year).

    Customers only pick the occasion, never a day: the admin assigns the delivery
    date later. A holiday order gets ``surcharge_percent`` on its items subtotal
    (snapshotted into ``Order.holiday_fee``). ``active`` is the single switch: it
    shows the option, the seasonal site decoration, and allows checkout.
    """

    class Theme(models.TextChoices):
        CHRISTMAS = "christmas", "Christmas"
        NEW_YEAR = "new_year", "New Year"

    THEME_EMOJI = {
        Theme.CHRISTMAS: "🎄",
        Theme.NEW_YEAR: "🎆",
    }

    name = models.CharField(max_length=100, help_text='Shown to customers, e.g. "Christmas".')
    theme = models.CharField(
        max_length=20,
        choices=Theme.choices,
        default=Theme.CHRISTMAS,
        help_text="Picks the icon and the website decoration style.",
    )
    surcharge_percent = models.DecimalField(
        max_digits=3,
        decimal_places=0,
        default=Decimal("15"),
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Holiday rate added to the items subtotal, in percent.",
    )
    delivery_window_label = models.CharField(
        max_length=120,
        blank=True,
        default="",
        help_text='Shown to customers, e.g. "Delivered 22–24 December".',
    )
    name_ru = models.CharField("Name (Russian)", max_length=150, blank=True, default="", db_default="")
    name_uk = models.CharField("Name (Ukrainian)", max_length=150, blank=True, default="", db_default="")
    delivery_window_label_ru = models.CharField(
        "Delivery window (Russian)", max_length=200, blank=True, default="", db_default=""
    )
    delivery_window_label_uk = models.CharField(
        "Delivery window (Ukrainian)", max_length=200, blank=True, default="", db_default=""
    )
    active = models.BooleanField(
        default=False,
        db_index=True,
        help_text=(
            "On: customers can choose this holiday at checkout and the website "
            "shows the seasonal decoration. Off: hidden and closed."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Holiday event"
        verbose_name_plural = "Holiday events"
        ordering = ["theme", "id"]

    def __str__(self):
        return self.label

    @property
    def emoji(self) -> str:
        return self.THEME_EMOJI.get(self.theme, "")

    @property
    def label(self) -> str:
        return f"{self.emoji} {self.name}".strip()

    def is_open(self) -> bool:
        return bool(self.active)

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        from api.services.holidays import invalidate_holiday_events_cache

        invalidate_holiday_events_cache()

    def delete(self, *args, **kwargs):
        result = super().delete(*args, **kwargs)
        from api.services.holidays import invalidate_holiday_events_cache

        invalidate_holiday_events_cache()
        return result


class OrderQuerySet(models.QuerySet):
    """Custom queryset: bulk ``status`` updates refresh denormalised product sales counters."""

    def update(self, **kwargs):
        order_ids: list[int] | None = None
        if "status" in kwargs:
            order_ids = list(self.values_list("pk", flat=True))
        rows = super().update(**kwargs)
        if order_ids:
            from api.services.product_sales import (
                schedule_product_sales_rebuild_for_orders,
            )

            schedule_product_sales_rebuild_for_orders(order_ids)
        return rows


# Order model
class Order(models.Model):
    class Source(models.TextChoices):
        FRONTEND = "frontend", "Frontend"
        ADMIN = "admin", "Admin"
        SYSTEM = "system", "System"

    objects = OrderQuerySet.as_manager()
    source = models.CharField(
        max_length=30,
        choices=Source.choices,
        default=Source.ADMIN,
        db_index=True,
        help_text="Where this order was created (frontend website, admin panel, or system).",
    )
    customer = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, related_name="orders", null=True
    )
    address = models.ForeignKey(
        Address, on_delete=models.SET_NULL, related_name="orders", null=True, blank=True
    )
    bill_use_delivery_address = models.BooleanField(default=True)
    billing_address = models.ForeignKey(
        BillingAddress,
        on_delete=models.SET_NULL,
        related_name="orders",
        null=True,
        blank=True,
    )
    notes = models.CharField(max_length=200, blank=True, null=True)
    delivery_date = models.DateField(null=True, blank=True)
    is_home_delivery = models.BooleanField(default=True, verbose_name="Home Delivery")
    delivery_fee_manual = models.BooleanField(
        default=False,
        help_text="Check to set the delivery fee manually",
    )
    delivery_fee = models.DecimalField(
        max_digits=5, decimal_places=2, default=0, validators=[MinValueValidator(0)]
    )
    discount = models.DecimalField(
        max_digits=5, decimal_places=2, default=0, validators=[MinValueValidator(0)]
    )
    # Wider than ``discount`` (which caps at 999.99) because multi-buy promos scale
    # with basket size. Snapshotted at checkout from api.services.promotions.
    promo_discount = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        default=0,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text=(
            "Automatic promotion discount (e.g. Jerky 5+1), recalculated when "
            "the order is saved. Applied on top of any coupon discount."
        ),
    )
    holiday_fee = models.DecimalField(
        max_digits=3,
        decimal_places=0,
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Holiday fee percentage (0-100)",
    )
    holiday_event = models.ForeignKey(
        "HolidayEvent",
        on_delete=models.PROTECT,
        related_name="orders",
        null=True,
        blank=True,
        help_text=(
            "Holiday the customer ordered for on the website. Its rate is "
            "snapshotted into Holiday fee when the order is placed."
        ),
    )
    created_at = models.DateTimeField(
        auto_now_add=True, help_text="Exact timestamp when order was created"
    )
    status = models.CharField(
        max_length=50,
        choices=[
            ("pending", "Pending"),
            ("paid", "Paid"),
            ("issued", "Issued"),
            ("ready_to_ship", "Ready to ship"),
            ("out_for_delivery", "Out for delivery"),
            ("delivered", "Delivered"),
            ("cancelled", "Cancelled"),
        ],
        default="pending",
    )
    invoice_link = models.CharField(
        max_length=200, blank=True, null=True
    )  # URL to the invoice PDF
    delivery_date_order_id = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name="Order ID",
        help_text="Auto-incrementing order ID per delivery date (starts at 1 for each date)",
    )

    # Stripe payment fields
    payment_intent_id = models.CharField(
        max_length=255, blank=True, null=True, help_text="Stripe Payment Intent ID"
    )
    payment_status = models.CharField(
        max_length=50,
        choices=[
            ("pending", "Pending"),
            ("succeeded", "Succeeded"),
            ("failed", "Failed"),
            ("canceled", "Canceled"),
        ],
        default="pending",
        help_text="Stripe payment status",
    )
    stripe_customer_id = models.CharField(
        max_length=255, blank=True, null=True, help_text="Stripe Customer ID"
    )
    weight = models.DecimalField(
        max_digits=10,
        decimal_places=3,
        null=True,
        blank=True,
        help_text=(
            "Parcel weight (kg) for Sendcloud: sum(product.weight×qty), min 0.1. "
            "Updated when the order or its lines are saved."
        ),
    )

    def ensure_shipping_details(self):
        """
        Return existing :class:`shipping.models.Shipment` (``related_name=shipping_details``)
        or create a checkout-only row (``status=draft``).
        """
        from django.core.exceptions import ObjectDoesNotExist
        from shipping.models import Shipment

        try:
            return self.shipping_details
        except ObjectDoesNotExist:
            return Shipment.objects.create(
                order=self,
                status=Shipment.Status.DRAFT,
            )

    class Meta:
        verbose_name_plural = "Orders"
        # ordering = ["-delivery_date"]
        # Duplicate-prevention removed
        indexes = [
            models.Index(
                fields=["delivery_date", "delivery_date_order_id"],
                name="order_delivery_date_id_idx",
            ),
        ]

    def __str__(self):
        return f"Order #{self.id} by {self.customer}"

    @property
    def sum_price(self):
        """Calculate the total items price."""
        result = 0
        for item in self.items.all():
            total_price = item.get_total_price()
            if total_price and total_price != "":
                result += total_price
        return result

    @property
    def total_price(self):
        """Calculate the total price of the order including holiday fee, discounts and delivery fee."""
        from decimal import Decimal

        # Total = sum_price + holiday_fee + delivery_fee - discount - promo_discount
        total = (
            self.sum_price
            + self.holiday_fee_amount
            + self.delivery_fee
            - self.discount
            - (self.promo_discount or Decimal("0"))
        )
        # Round to 2 decimal places (consistent with OrderItem.get_total_price pattern)
        return round(total, 2)

    @property
    def promo_free_units(self):
        """Total units given away free across the order's lines (frozen at checkout)."""
        from decimal import Decimal

        total = sum(
            (item.free_quantity or Decimal("0")) for item in self.items.all()
        )
        return int(Decimal(str(total)))

    @property
    def promo_label(self) -> str:
        """Human label for the applied promotion ('' when the order has no promo)."""
        if not self.promo_discount:
            return ""
        from api.services.promotions import promo_label_for_items

        return promo_label_for_items(self.items.all())

    @property
    def holiday_fee_amount(self):
        """Calculate the actual holiday fee amount based on percentage."""
        from decimal import Decimal

        return self.sum_price * (self.holiday_fee / Decimal("100"))

    @property
    def total_items(self):
        return sum(item.quantity for item in self.items.all())

    @property
    def total_weight(self):
        """Calculate the total weight of all items in the order."""
        total = Decimal(0)
        for item in self.items.all():
            # Use product weight if available, otherwise fall back to 0
            if item.product and item.product.weight:
                total += item.product.weight * item.quantity
        return total

    def get_order_details(self):
        return {
            "order_id": self.id,
            "customer": self.customer,
            "delivery_date": self.delivery_date.strftime("%Y-%m-%d"),
            "total_price": self.get_total_price(),
            "items": [item.get_item_details() for item in self.items.all()],
        }

    def get_delivery_address(self):
        """
        Address record used for courier/post shipment: order FK, else profile address.
        Matches the fallback used by :meth:`customer_address` / checkout display.
        """
        if self.address_id:
            return self.address
        if self.customer_id:
            profile = getattr(self.customer, "profile", None)
            if profile and profile.address_id:
                return profile.address
        return None

    def billing_address_fields(self) -> dict[str, str | None]:
        """
        Effective billing address for this order (invoices / credit notes).

        - If bill_use_delivery_address: use the shipping/delivery address.
        - Otherwise: use the order billing address, falling back to the
          customer's saved BillingAddress.
        """
        empty = {
            "company_name": None,
            "contact_name": None,
            "address_line": None,
            "address_line2": None,
            "city": None,
            "postal_code": None,
        }

        if self.bill_use_delivery_address:
            address = self.get_delivery_address()
            if not address:
                return empty
            return {
                "company_name": None,
                "contact_name": None,
                "address_line": address.address_line,
                "address_line2": address.address_line2,
                "city": address.city,
                "postal_code": address.postal_code,
            }

        billing = self.billing_address
        if billing is None and self.customer_id:
            profile = getattr(self.customer, "profile", None)
            if profile:
                billing = profile.billing_address
        if billing:
            return billing.as_dict()
        return empty

    @property
    def customer_address(self):
        # Use order's address if it exists, otherwise fall back to customer's profile address
        address = self.get_delivery_address()
        if not address:
            return "No Address"
        return (
            f"{address.address_line + ', ' if address.address_line else ''}"
            f"{address.address_line2 + ', ' if address.address_line2 else ''}"
            f"{address.city + ', ' if address.city else ''}"
            f"{address.postal_code if address.postal_code else ''}"
        )

    def add_item_safely(self, product, quantity):
        """
        Add an item to the order. Raises ValidationError if the item already exists.
        Returns the OrderItem instance.
        """
        from django.db import transaction

        with transaction.atomic():
            # Check if item already exists
            existing_item = (
                OrderItem.objects.select_for_update()
                .filter(order=self, product=product)
                .first()
            )

            if existing_item:
                raise ValidationError(
                    f"Product '{product.name}' already exists in this order. "
                    f"Please update the existing item instead of adding a duplicate."
                )

            # Create new item
            order_item = OrderItem.objects.create(
                order=self, product=product, quantity=quantity
            )

            return order_item

    def check_for_duplicate_orders(self, time_window_seconds=3):
        """
        Check if there are orders created by the same user within the time window.
        Returns a list of recent orders from the same customer.
        """
        from datetime import timedelta

        from django.utils import timezone

        if not self.customer:
            return []

        # Get recent orders for the same customer within the time window
        recent_time = timezone.now() - timedelta(seconds=time_window_seconds)
        recent_orders = Order.objects.filter(
            customer=self.customer,
            created_at__gte=recent_time,
        ).exclude(pk=self.pk if self.pk else None)

        return recent_orders

    def save(self, *args, **kwargs):
        """
        Override save to:
        1. Auto-assign delivery_date_order_id (per delivery_date auto-increment)
        2. Reassign delivery_date_order_id when delivery_date changes
        3. Prevent duplicate orders and ensure proper delivery fee calculation.

        The delivery_date_order_id is calculated atomically using database locks
        to ensure thread-safety in concurrent scenarios.
        """
        from django.db import transaction
        from django.db.models import Max
        from django.utils import timezone

        # Check if delivery_date has changed for existing orders
        old_delivery_date = None
        previous_status = None
        needs_reassignment = False

        if self.pk:
            try:
                old_instance = Order.objects.get(pk=self.pk)
                old_delivery_date = old_instance.delivery_date
                previous_status = old_instance.status
                # Check if delivery_date changed
                if old_delivery_date != self.delivery_date:
                    needs_reassignment = True
            except Order.DoesNotExist:
                # New order, will be handled below
                pass

        if (
            previous_status
            and previous_status != "ready_to_ship"
            and self.status == "ready_to_ship"
        ):
            from django.core.exceptions import ValidationError

            from api.services.order_ready_to_ship import (
                complete_ready_to_ship_prerequisites,
            )

            result = complete_ready_to_ship_prerequisites(self)
            if not result.ok:
                raise ValidationError({"status": result.message})

        # Auto-assign or reassign delivery_date_order_id
        # Conditions:
        # 1. New order without delivery_date_order_id
        # 2. Existing order where delivery_date changed
        # 3. Order without delivery_date_order_id (shouldn't happen, but handle it)
        if self.delivery_date:
            if not self.delivery_date_order_id or needs_reassignment:
                with transaction.atomic():
                    # Use select_for_update to lock rows and prevent race conditions
                    # This ensures thread-safety when multiple orders are created
                    # simultaneously for the same delivery_date

                    # Lock all orders with the same delivery_date to prevent concurrent inserts
                    # from getting the same delivery_date_order_id
                    # Exclude current order to avoid locking ourselves
                    locked_orders = (
                        Order.objects.filter(delivery_date=self.delivery_date)
                        .exclude(pk=self.pk if self.pk else None)
                        .select_for_update()
                    )

                    # Get the maximum delivery_date_order_id for this delivery_date
                    # This query runs within the locked transaction
                    max_order = locked_orders.aggregate(
                        max_id=Max("delivery_date_order_id")
                    )
                    max_id = max_order["max_id"]

                    # If no orders exist for this delivery_date, start at 1
                    # Otherwise, increment by 1
                    self.delivery_date_order_id = (max_id + 1) if max_id else 1
        else:
            # No delivery_date, clear the order_id
            self.delivery_date_order_id = None

        # Check for potential duplicates before saving
        if not self.pk and self.customer:
            recent_orders = self.check_for_duplicate_orders()
            if recent_orders.exists():
                # Log the potential duplicate but don't prevent save
                # This is just for monitoring purposes
                print(
                    f"Warning: Potential duplicate order detected for customer {self.customer}"
                )

        # Call parent save
        super().save(*args, **kwargs)
        self.refresh_weight()

    def refresh_weight(self) -> None:
        """Recompute and persist :meth:`weight` from current lines."""
        if not self.pk:
            return
        from shipping.sendcloud_shipping import ShippingService

        items = list(self.items.select_related("product").all())
        if not items:
            Order.objects.filter(pk=self.pk).update(weight=None)
            self.weight = None
            return
        w = max(ShippingService.parcel_weight_kg_from_line_items(items), 0.1)
        dec = Decimal(str(w)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
        Order.objects.filter(pk=self.pk).update(weight=dec)
        self.weight = dec

    def calculate_delivery_fee_and_home_status(self):
        """
        Calculate delivery fee and home delivery status based on order items.
        Returns a tuple (is_home_delivery, delivery_fee).
        Uses Royal Mail pricing for post-delivery group categories (same as cart).
        """
        from decimal import Decimal

        from api.services.post_delivery_categories import (
            product_has_post_delivery_category,
        )

        if self.delivery_fee_manual:
            return self.is_home_delivery, self.delivery_fee

        items = self.items.select_related("product").all()
        if not items.exists():
            return True, Decimal("10")

        has_non_post_items = any(
            item.product and not product_has_post_delivery_category(item.product)
            for item in items
        )

        if has_non_post_items:
            merch = Decimal(0)
            for item in items:
                tp = item.get_total_price()
                if tp != "":
                    merch += Decimal(str(tp))
            if merch >= Decimal("200"):
                return True, Decimal("0")
            return True, Decimal("10")  # Home delivery for non-post items

        # All items are post-suitable — courier pricing via Sendcloud.
        from shipping.sendcloud_shipping import ShippingService

        total_weight = ShippingService.parcel_weight_kg_from_line_items(items)
        addr = self.get_delivery_address()
        postal = (addr.postal_code or "").strip() if addr else ""
        delivery_fee = ShippingService.get_delivery_fee_by_weight(
            total_weight,
            to_country="GB",
            to_postal_code=postal or None,
        )
        return False, delivery_fee

    def calculate_delivery_fee_and_home_status_from_items(self, items_data):
        """
        Calculate delivery fee and home delivery status using a list of items
        that may not yet be persisted. Each item in items_data must include
        keys: "product" (Product instance or id) and "quantity" (Decimal/float).
        """
        from decimal import Decimal

        if self.delivery_fee_manual:
            return self.is_home_delivery, self.delivery_fee

        # Normalize items to (Product instance, quantity)
        product_ids = []
        normalized = []
        for item in items_data or []:
            product = item.get("product")
            quantity = item.get("quantity")
            if not product or not quantity:
                continue
            if isinstance(product, int):
                product_ids.append(product)
                normalized.append((product, quantity))
            else:
                normalized.append((product, quantity))

        # Fetch missing Product instances in bulk
        if product_ids:
            from .models import Product as ProductModel

            id_to_product = {
                p.id: p for p in ProductModel.objects.filter(id__in=product_ids)
            }
            normalized = [
                (id_to_product.get(p) if isinstance(p, int) else p, q)
                for p, q in normalized
                if (id_to_product.get(p) if isinstance(p, int) else p) is not None
            ]

        if not normalized:
            return True, Decimal("10")

        from api.services.post_delivery_categories import (
            product_has_post_delivery_category,
        )

        has_non_post_items = any(
            prod and not product_has_post_delivery_category(prod)
            for prod, _ in normalized
        )
        if has_non_post_items:
            merch = sum(
                (prod.price * Decimal(str(q))) for prod, q in normalized if prod
            )
            if merch >= Decimal("200"):
                return True, Decimal("0")
            return True, Decimal("10")

        from shipping.sendcloud_shipping import ShippingService

        total_weight = ShippingService.parcel_weight_kg_from_product_qty_pairs(
            normalized
        )
        delivery_fee = ShippingService.get_delivery_fee_by_weight(
            total_weight,
            to_country=None,
            to_postal_code=None,
        )
        return False, delivery_fee

    def update_delivery_fee_and_home_status(self):
        """Update delivery fee and home status if not manually set."""
        if not self.delivery_fee_manual:
            is_home_delivery, delivery_fee = (
                self.calculate_delivery_fee_and_home_status()
            )

            if (
                self.is_home_delivery != is_home_delivery
                or self.delivery_fee != delivery_fee
            ):
                self.is_home_delivery = is_home_delivery
                self.delivery_fee = delivery_fee
                self.save(update_fields=["is_home_delivery", "delivery_fee"])


# OrderItem model
class OrderItem(models.Model):
    order = models.ForeignKey(Order, related_name="items", on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True)
    quantity = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
        blank=False,
        null=False,
    )
    # Historical data fields - store item information at time of purchase
    item_name = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        help_text="Stored item name at time of purchase (preserved if product is deleted)",
    )
    # The same snapshot in the customer languages, for the customer's order history.
    # Empty when the product had no translation yet; readers then fall back to English.
    item_name_ru = models.CharField(
        "Item name (Russian)", max_length=300, blank=True, default="", db_default=""
    )
    item_name_uk = models.CharField(
        "Item name (Ukrainian)", max_length=300, blank=True, default="", db_default=""
    )
    item_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
        help_text="Stored item price at time of purchase (preserved if product is deleted)",
    )
    # Matches the ``quantity`` type so free units can be compared/summed with it.
    free_quantity = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0)],
        help_text=(
            "Units on this line given away by an automatic promotion. Included in "
            "quantity (not added to it); their value is deducted via promo_discount."
        ),
    )

    class Meta:
        verbose_name_plural = "Order Items"

    def __str__(self):
        name = (
            self.item_name
            if self.item_name
            else (self.product.name if self.product else "Deleted product")
        )
        return f"{name} - {self.quantity}"

    def save(self, *args, **kwargs):
        """
        Automatically populate item_name and item_price snapshots from product.
        Only populates if snapshots are empty (fallback for programmatic creation).

        Note: When saving through admin form, the form's save() method handles
        snapshot updates. This method only acts as a fallback.
        """
        # Only populate snapshots if they're empty (fallback for non-form saves)
        if self.product:
            if not self.item_name:
                self.snapshot_names()
            elif self._state.adding and not (self.item_name_ru or self.item_name_uk):
                # Created with an explicit English name: still freeze the translations.
                self.item_name_ru = self._translated_snapshot("ru")
                self.item_name_uk = self._translated_snapshot("uk")
            if self.item_price is None:
                self.item_price = self.product.price

        super().save(*args, **kwargs)
        if self.order_id:
            order = Order.objects.get(pk=self.order_id)
            order.refresh_weight()
            from api.services.promotions import apply_promo_to_order

            apply_promo_to_order(order)

    def delete(self, *args, **kwargs):
        oid = self.order_id
        super().delete(*args, **kwargs)
        if oid:
            o = Order.objects.filter(pk=oid).first()
            if o:
                o.refresh_weight()
                from api.services.promotions import apply_promo_to_order

                apply_promo_to_order(o)

    def get_total_price(self):
        """
        Calculate total price using the price at time of order (item_price snapshot).
        Only falls back to current product.price when item_price was never set (legacy data).
        """
        if not self.quantity:
            return ""

        # Prefer snapshot price whenever available so order/invoice totals stay consistent
        price = (
            self.item_price
            if self.item_price is not None
            else (self.product.price if self.product else None)
        )

        if price is None:
            return ""

        return round(price * self.quantity, 2)

    @property
    def unit_price(self):
        """Price of one unit: the ``item_price`` snapshot, else the live product price."""
        if self.item_price is not None:
            return self.item_price
        return self.product.price if self.product else None

    def get_promo_discount(self):
        """Monetary value of the free units on this line (0.00 when no promo applies)."""
        if not self.free_quantity:
            return Decimal("0.00")
        price = self.unit_price
        if price is None:
            return Decimal("0.00")
        return round(price * self.free_quantity, 2)

    def get_net_total_price(self):
        """Line total after the promotion. ``get_total_price()`` stays gross."""
        gross = self.get_total_price()
        if gross == "" or gross is None:
            return gross
        return round(Decimal(str(gross)) - self.get_promo_discount(), 2)

    def snapshot_names(self) -> None:
        """Freeze the product's name, in every site language, onto this line."""
        if not self.product:
            return
        self.item_name = self.product.display_name
        self.item_name_ru = self._translated_snapshot("ru")
        self.item_name_uk = self._translated_snapshot("uk")

    def _translated_snapshot(self, language: str) -> str:
        # Only a real translation is frozen: an English fallback would stop the line
        # from picking up the translation once it exists (see ``customer_item_name``).
        if not (getattr(self.product, f"name_{language}", "") or "").strip():
            return ""
        return self.product.localized_display_name(language)[:300]

    def customer_item_name(self, language: str | None = None) -> str:
        """The line's name for the customer, in their language, as it was when bought."""
        from localization.content import current_language

        language = language or current_language()
        if language != "en":
            frozen = (getattr(self, f"item_name_{language}", "") or "").strip()
            if frozen:
                return frozen
            # Bought before a translation existed: the product's translation today is the
            # best customer-language name there is (the English snapshot otherwise).
            if self.product and (getattr(self.product, f"name_{language}", "") or "").strip():
                return self.product.localized_display_name(language)
        if self.item_name:
            return self.item_name
        return self.product.name if self.product else "Deleted product"

    def get_item_details(self):
        """
        Return item details using stored information when product is deleted.
        """
        product_id = self.product.id if self.product else None
        product_name = (
            self.item_name
            if self.item_name
            else (self.product.name if self.product else "Deleted product")
        )

        return {
            "product_id": product_id,
            "product_name": product_name,
            "quantity": self.quantity,
            "total_price": str(self.get_total_price()),
        }


# Wishlist model (similar to Cart)
class Wishlist(models.Model):
    user = models.OneToOneField(
        CustomUser, on_delete=models.CASCADE, related_name="wishlist"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Wishlists"

    def __str__(self):
        return f"Wishlist for {self.user.name}"

    @property
    def total_items(self):
        """Calculate the total number of items in the wishlist."""
        return self.items.count()

    def get_wishlist_details(self):
        return {
            "id": self.id,
            "user": self.user.name,
            "total_items": self.total_items,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "items": [item.get_wishlist_item_details() for item in self.items.all()],
        }


# WishlistItem model (similar to CartItem)
class WishlistItem(models.Model):
    wishlist = models.ForeignKey(
        Wishlist, related_name="items", on_delete=models.CASCADE
    )
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    added_date = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "Wishlist Items"
        ordering = ["-added_date"]
        unique_together = [
            "wishlist",
            "product",
        ]  # Prevent duplicate products in wishlist

    def __str__(self):
        return f"{self.product.name} in {self.wishlist.user.name}'s wishlist"

    def get_wishlist_item_details(self):
        return {
            "id": self.id,
            "product_id": self.product.id,
            "product_name": self.product.name,
            "product_price": str(self.product.price),
            "product_description": self.product.description,
            "product_categories": self.product.get_categories(),
            "added_date": self.added_date.isoformat(),
        }


# Cart model
class Cart(models.Model):
    user = models.OneToOneField(
        CustomUser, on_delete=models.CASCADE, related_name="cart"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    notes = models.CharField(max_length=200, blank=True, null=True)
    delivery_date = models.DateField(null=True, blank=True)
    is_home_delivery = models.BooleanField(default=True, verbose_name="Home Delivery")
    delivery_fee = models.DecimalField(
        max_digits=5, decimal_places=2, default=0, validators=[MinValueValidator(0)]
    )
    discount = models.DecimalField(
        max_digits=5, decimal_places=2, default=0, validators=[MinValueValidator(0)]
    )
    holiday_event = models.ForeignKey(
        "HolidayEvent",
        on_delete=models.SET_NULL,
        related_name="+",
        null=True,
        blank=True,
        help_text="Holiday the customer is ordering for (empty = regular order).",
    )

    class Meta:
        verbose_name_plural = "Carts"

    def __str__(self):
        return f"Cart for {self.user.name}"

    #: Checkout answer (409) when switched-off products were just dropped from the basket.
    ITEMS_REMOVED_ERROR = {
        "error": (
            "Some items in your basket are no longer available and were removed. "
            "Please review your basket."
        ),
        "code": "cart_items_removed",
    }

    def drop_inactive_items(self) -> int:
        """Remove lines whose product was switched off (``active=False``); return how many.

        The storefront can't show such a product (its page answers 404), so a line left
        behind is invisible on the cart page yet still counted in the header badge, and a
        "sent by post" one keeps the basket a parcel, blocking a holiday order type.
        """
        removed, _ = self.items.filter(product__active=False).delete()
        if removed:
            # A caller that prefetched ``items`` would otherwise keep reading the deleted
            # lines from that cache (``sum_price`` and the delivery fee use it).
            getattr(self, "_prefetched_objects_cache", {}).pop("items", None)
        return removed

    @property
    def sum_price(self):
        """Calculate the total items price (before delivery fee and discount)."""
        return sum(item.get_total_price() for item in self.items.all())

    @property
    def promo_summary(self):
        """
        Live :class:`api.services.promotions.PromoResult` for this cart.

        Carts are working data, never snapshots, so the promo is always recomputed
        from the current lines. Orders freeze it into ``Order.promo_discount``.
        """
        from api.services.promotions import compute_promo, promo_cart_items

        return compute_promo(promo_cart_items(self).all())

    @property
    def promo_discount(self):
        """Automatic promotion discount (e.g. Jerky 5+1) for the current lines."""
        return self.promo_summary.discount

    @property
    def holiday_fee_percent(self):
        """Holiday rate (%) for this cart: only for home-delivery holiday carts."""
        if self.holiday_event_id and self.is_home_delivery and self.holiday_event:
            return self.holiday_event.surcharge_percent
        return Decimal("0")

    @property
    def holiday_fee_amount(self):
        """Same formula as :attr:`Order.holiday_fee_amount` so cart and order agree."""
        percent = self.holiday_fee_percent
        if not percent:
            return Decimal("0")
        return Decimal(str(self.sum_price)) * (percent / Decimal("100"))

    @property
    def total_price(self):
        """Total including holiday fee, delivery fee and discounts (mirrors Order)."""
        total = (
            self.sum_price
            + self.holiday_fee_amount
            + self.delivery_fee
            - self.discount
            - self.promo_discount
        )
        return round(total, 2)

    @property
    def total_items(self):
        """Calculate the total number of items in the cart."""
        return sum(item.quantity for item in self.items.all())

    @property
    def total_weight(self):
        """Calculate the total weight of all items in the cart."""
        total = Decimal(0)
        for item in self.items.all():
            if item.product and item.product.weight:
                total += item.product.weight * item.quantity
        return total


# CartItem model
class CartItem(models.Model):
    cart = models.ForeignKey(Cart, related_name="items", on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    quantity = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
        default=1,
    )
    added_date = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "Cart Items"
        ordering = ["-added_date"]
        unique_together = ["cart", "product"]  # Prevent duplicate products in cart

    def __str__(self):
        return f"{self.product.name} x {self.quantity}"

    def get_total_price(self):
        """Calculate the total price for this cart item."""
        return round(self.product.price * self.quantity, 2)
