import csv
import io
import os
import sys
import tempfile
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from account.address_validation import (
    PROFILE_DELIVERY_ADDRESS_REQUIRED_MESSAGE,
    profile_delivery_address_errors,
    validate_street_address,
)
from account.billing_address import upsert_profile_billing_address
from account.latin_validation import add_latin_script_errors
from account.models import CustomUser, Profile
from billing.models import (
    CreditNote,
    Invoice,
    create_credit_note,
    create_invoice,
)
from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import (
    Case,
    CharField,
    Count,
    DecimalField,
    Exists,
    F,
    OuterRef,
    Q,
    Sum,
    Value,
    When,
)
from django.db.models.expressions import ExpressionWrapper
from django.db.models.functions import Coalesce, Round
from django.forms import ModelForm
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.template.loader import render_to_string
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import escape, format_html, format_html_join
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _
from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from localization.admin import TranslationAdminMixin
from shipping.admin import _tracking_url_link_html
from shipping.models import Shipment

from .forms import (
    CategoryGroupAdminForm,
    FamilyProductForm,
    FamilyProductFormSet,
    OrderItemInlineForm,
    OrderItemInlineFormSet,
    ProductCategoryAdminForm,
    ProductFamilyAdminForm,
    ProductImageAdminForm,
    ProductImageInlineForm,
    ReviewImageInlineForm,
)
from .search_text import whole_word_regex_pattern
from .models import (
    Cart,
    CartItem,
    CategoryGroup,
    CustomUser,
    HolidayEvent,
    Order,
    OrderItem,
    Product,
    ProductCategory,
    ProductFamily,
    ProductImage,
    ProductReview,
    ReviewImage,
    Wishlist,
    WishlistItem,
)


def _phone_to_whatsapp_url(phone):
    """
    Build a WhatsApp link for a UK phone number.
    Format: https://wa.me/[number] with no +, spaces, dashes, or leading 0.
    UK: 44 + 10-digit number (e.g. 07911123456 -> 447911123456).
    """
    if not phone:
        return None
    digits = "".join(c for c in str(phone) if c.isdigit())
    # Strip leading zeros so 00447911123456 and 07911123456 normalize correctly
    digits = digits.lstrip("0") or "0"
    if digits == "0":
        return None
    # UK local format: 10 digits starting with 7 (e.g. 7911123456 from 07911123456)
    if len(digits) == 10 and digits[0] == "7":
        digits = "44" + digits
    # Already international UK (44...); leave as is
    return f"https://wa.me/{digits}"


def _phone_display_with_links(phone_str):
    """
    Display phone number exactly as stored, making it clickable for WhatsApp.
    Preserves original format including all characters, spaces, dashes, + signs, etc.
    Only uses stripped digits internally for WhatsApp URL generation.

    """
    if not phone_str or not phone_str.strip():
        return None
    
    # Store original text before any processing - keep it exactly as stored
    original_text = phone_str.strip()
    
    # Handle multiple phone numbers separated by '+' (preserve original format)
    if "+" in original_text:
        parts = original_text.split("+")
        link_parts = []
        for i, part in enumerate(parts):
            part = part.strip()
            if not part:
                continue
            
            # For each part, try to create WhatsApp link using stripped digits
            # but display the original part text
            whatsapp_url = _phone_to_whatsapp_url(part)
            
            # Preserve the original part text including any formatting
            display_text = part
            
            # Add back the '+' separator if not the first part
            if i > 0:
                display_text = "+" + display_text
            
            if whatsapp_url:
                link_parts.append(
                    format_html(
                        '<a href="{}" target="_blank" rel="noopener">{}</a>',
                        whatsapp_url,
                        display_text,
                    )
                )
            else:
                # No valid number in this part; show original text as-is
                link_parts.append(display_text)
        
        return mark_safe(" ".join(str(p) for p in link_parts))
    else:
        # Single phone number - preserve original format
        whatsapp_url = _phone_to_whatsapp_url(original_text)
        
        if whatsapp_url:
            # Make it clickable while preserving original format exactly
            return format_html(
                '<a href="{}" target="_blank" rel="noopener">{}</a>',
                whatsapp_url,
                original_text,
            )
        else:
            # No valid number found, just return original text as-is
            return original_text


class OrderAdminForm(ModelForm):
    """Custom form for Order admin with editable billing address fields."""

    bill_company_name = forms.CharField(
        label="Billing company name", required=False
    )
    bill_contact_name = forms.CharField(
        label="Billing contact name", required=False
    )
    bill_address_line = forms.CharField(
        label="Billing address line", required=False
    )
    bill_address_line2 = forms.CharField(
        label="Billing address line 2", required=False
    )
    bill_city = forms.CharField(label="Billing city", required=False)
    bill_postal_code = forms.CharField(
        label="Billing postal code", required=False
    )

    class Meta:
        model = Order
        exclude = ("billing_address",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        billing = None
        if self.instance.pk and self.instance.billing_address_id:
            billing = self.instance.billing_address
        elif self.instance.customer_id:
            profile = getattr(self.instance.customer, "profile", None)
            if profile:
                billing = profile.billing_address

        if billing and "bill_company_name" in self.fields:
            self.fields["bill_company_name"].initial = billing.company_name
            self.fields["bill_contact_name"].initial = billing.contact_name
            self.fields["bill_address_line"].initial = billing.address_line
            self.fields["bill_address_line2"].initial = billing.address_line2
            self.fields["bill_city"].initial = billing.city
            self.fields["bill_postal_code"].initial = billing.postal_code

    def clean(self):
        cleaned_data = super().clean()

        add_latin_script_errors(
            self,
            (
                "bill_company_name",
                "bill_contact_name",
                "bill_address_line",
                "bill_address_line2",
                "bill_city",
                "bill_postal_code",
            ),
        )

        status = cleaned_data.get("status")
        if (
            status == "ready_to_ship"
            and self.instance.pk
            and self.instance.status != "ready_to_ship"
        ):
            from api.services.order_ready_to_ship import (
                complete_ready_to_ship_prerequisites,
            )

            # Invalidate the form (no save) when courier prerequisites fail.
            # Never raise uncaught errors here — show them on the status field.
            try:
                result = complete_ready_to_ship_prerequisites(self.instance)
            except Exception as exc:
                self.add_error(
                    "status",
                    f"Order #{self.instance.pk} was not marked ready to ship: {exc}",
                )
            else:
                if not result.ok:
                    self.add_error("status", result.message)

        customer = cleaned_data.get("customer")
        # Admin orders use the customer's profile delivery address when the
        # order has no address of its own. Require a complete profile address.
        if customer and not getattr(self.instance, "address_id", None):
            profile = getattr(customer, "profile", None)
            if profile_delivery_address_errors(profile):
                self.add_error(
                    "customer",
                    PROFILE_DELIVERY_ADDRESS_REQUIRED_MESSAGE,
                )

        if cleaned_data.get("bill_use_delivery_address", True):
            return cleaned_data

        if not customer:
            self.add_error(
                "customer",
                "Select a customer before setting a separate billing address.",
            )

        errors = validate_street_address(
            address_line=cleaned_data.get("bill_address_line"),
            address_line2=cleaned_data.get("bill_address_line2"),
            city=cleaned_data.get("bill_city"),
            postal_code=cleaned_data.get("bill_postal_code"),
            require_line2=False,
        )
        field_map = {
            "address_line": "bill_address_line",
            "address_line2": "bill_address_line2",
            "city": "bill_city",
            "postal_code": "bill_postal_code",
        }
        for key, message in errors.items():
            self.add_error(field_map[key], message)

        return cleaned_data


class ProductImageInline(admin.TabularInline):
    model = ProductImage
    form = ProductImageInlineForm
    extra = 1
    fields = ["image_preview", "image_file", "image_url", "sort_order", "alt_text"]
    readonly_fields = ["image_preview"]
    ordering = ["sort_order"]

    class Media:
        css = {"all": ("admin/css/product_image_inline.css",)}
        js = ("admin/js/product_image_preview.js",)

    def image_preview(self, obj):
        # The shop shows every photo in a square frame, cropped from the centre
        # (object-fit: cover). The preview is that same square, so what the admin sees
        # here is what customers see. A new row has no photo yet: the placeholder is
        # replaced by product_image_preview.js as soon as a file or URL is chosen.
        url = obj.image_url if obj and obj.pk else ""
        classes = ["product-photo-preview"]
        if not url:
            classes.append("is-empty")
        elif obj.sort_order == 0 or (
            obj.product and obj.product.images.first() == obj
        ):
            classes.append("is-primary")
        # No src on an empty box: an empty src would make the browser re-request the page.
        img = format_html('<img src="{}" alt="">', url) if url else format_html('<img alt="">')
        return format_html(
            '<div class="{}" data-original="{}">{}'
            '<span class="product-photo-preview__empty">No photo<br>yet</span>'
            '<span class="product-photo-preview__badge">Main photo</span>'
            "</div>",
            " ".join(classes),
            url or "",
            img,
        )

    image_preview.short_description = "Preview (square, as on the site)"


class ReviewImageInline(admin.TabularInline):
    model = ReviewImage
    form = ReviewImageInlineForm
    extra = 1
    fields = ["image_preview", "image_file", "image_url", "sort_order", "alt_text"]
    readonly_fields = ["image_preview"]
    ordering = ["sort_order"]

    class Media:
        css = {"all": ("admin/css/product_image_inline.css",)}

    def image_preview(self, obj):
        if obj.image_url:
            return format_html(
                '<img src="{}" style="max-width: 100px; max-height: 100px; object-fit: contain; '
                'border: 1px solid #ddd; border-radius: 4px; padding: 2px;" />',
                obj.image_url,
            )
        return format_html(
            '<div style="width: 100px; height: 100px; border: 2px dashed #ccc; border-radius: 4px; '
            'display: flex; align-items: center; justify-content: center; color: #999; font-size: 11px; text-align: center;">'
            "No image<br>yet</div>"
        )

    image_preview.short_description = "Preview"


# @admin.register(ProductImage)
# class ProductImageAdmin(admin.ModelAdmin):
#     form = ProductImageAdminForm
#     list_display = ["product", "image_preview_thumb", "sort_order", "is_primary_display", "created_at"]
#     list_filter = ["product"]
#     search_fields = ["product__name", "alt_text"]
#     ordering = ["product", "sort_order"]
#     autocomplete_fields = ["product"]

#     fieldsets = (
#         ('Product', {
#             'fields': ('product',)
#         }),
#         ('Image', {
#             'fields': ('image_file', 'image_url', 'alt_text'),
#             'description': 'Upload an image file or provide a URL. If you upload a file, it will be automatically uploaded to R2 storage.'
#         }),
#         ('Display Settings', {
#             'fields': ('sort_order',),
#             'description': 'The first image (sort_order = 0) is automatically the primary image.'
#         }),
#     )

#     def image_preview_thumb(self, obj):
#         if obj.image_url:
#             is_primary = obj.is_primary
#             border_color = "#4CAF50" if is_primary else "#ddd"
#             return format_html(
#                 '<img src="{}" style="max-width: 50px; max-height: 50px; object-fit: contain; border: 2px solid {}; border-radius: 4px;" />',
#                 obj.image_url,
#                 border_color
#             )
#         return format_html(
#             '<span style="color: #999; font-size: 11px;">No image</span>'
#         )

#     image_preview_thumb.short_description = "Preview"

#     def is_primary_display(self, obj):
#         """Display if this is the primary image (first by sort_order)."""
#         return obj.is_primary

#     is_primary_display.boolean = True
#     is_primary_display.short_description = "Primary"


class ProductAdminForm(forms.ModelForm):
    """Products in a family take their categories from the family."""

    class Meta:
        model = Product
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "categories" in self.fields:
            self.fields["categories"].required = False
            self.fields["categories"].help_text = (
                "Ignored when the product belongs to a family — the family's "
                "categories are used instead."
            )

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("family") and "categories" in self.fields:
            if not cleaned.get("categories"):
                self.add_error(
                    "categories",
                    "Choose at least one category (or put the product in a family "
                    "that has categories).",
                )
        return cleaned


@admin.register(Product)
class ProductAdmin(TranslationAdminMixin, admin.ModelAdmin):
    form = ProductAdminForm
    list_display = [
        "name",
        "family",
        "filling",
        "size",
        "storage",
        "ships_by_post",
        "available_for",
        "get_price",
        "get_vat_display",
        "sold_quantity",
        "sold_orders_count",
        "get_categories",
    ]
    list_editable = ["storage", "ships_by_post", "available_for"]
    list_filter = [
        "active",
        "available_for",
        "storage",
        "ships_by_post",
        ("family", admin.EmptyFieldListFilter),
        "categories",
        "vat",
    ]
    filter_horizontal = ["categories"]
    search_fields = ["name", "filling", "family__name"]
    ordering = ["name"]
    autocomplete_fields = ["family"]
    inlines = [ProductImageInline]
    readonly_fields = ["sold_quantity", "sold_orders_count", "created_at", "get_family_siblings"]
    actions = ["create_family_from_selected"]
    fields = [
        "name",
        "description",
        "active",
        "available_for",
        "family",
        "filling",
        "size",
        "storage",
        "ships_by_post",
        "get_family_siblings",
        "base_price",
        "holiday_fee",
        "vat",
        "weight",
        "categories",
        "promo_group",
        "sold_quantity",
        "sold_orders_count",
        "created_at",
    ]

    @admin.display(description="Other products on the same card")
    def get_family_siblings(self, obj):
        if not obj or not obj.pk or not obj.family_id:
            return "—"
        siblings = obj.family.products.exclude(pk=obj.pk).order_by("filling", "size", "storage")
        if not siblings:
            return "—"
        return ", ".join(
            f"{p.filling or p.name} · {p.size + ' · ' if p.size else ''}{p.get_storage_display()} "
            f"#{p.pk}{'' if p.active else ' (inactive)'}"
            for p in siblings
        )

    @admin.action(description="Put selected products on one card (create a family)")
    def create_family_from_selected(self, request, queryset):
        products = list(queryset.order_by("id"))
        if len(products) < 2:
            self.message_user(request, "Select at least two products.", level=messages.ERROR)
            return None
        already = [p for p in products if p.family_id]
        if already:
            self.message_user(
                request,
                "Already on a card: " + ", ".join(f"#{p.pk}" for p in already)
                + ". Remove them from their family first.",
                level=messages.ERROR,
            )
            return None
        words = [p.name.split() for p in products]
        common = []
        for group in zip(*words):
            if len({w.lower() for w in group}) == 1:
                common.append(group[0])
            else:
                break
        name = " ".join(common).strip() or products[0].name
        with transaction.atomic():
            promos = {p.promo_group for p in products}
            family = ProductFamily.objects.create(
                name=name, promo_group=promos.pop() if len(promos) == 1 else ""
            )
            Product.objects.filter(pk__in=[p.pk for p in products]).update(family=family)
            from api.services.product_families import sync_family_categories
            from api.signals import invalidate_category_list_caches, invalidate_product_list_caches

            sync_family_categories(family, adopt=True)
            invalidate_category_list_caches()
            invalidate_product_list_caches()
        self.message_user(
            request,
            f"Created card '{family.name}'. Fill in each product's filling / size / storage "
            "and check the card title.",
            level=messages.SUCCESS,
        )
        return HttpResponseRedirect(
            reverse("admin:api_productfamily_change", args=[family.pk])
        )

    class Media:
        js = ("admin/js/prevent_double_submit.js",)

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.prefetch_related("categories", "images").distinct()

    def get_price(self, obj):
        """Display the calculated final price."""
        return f"£{obj.price}"

    get_price.short_description = "Final Price"

    def get_vat_display(self, obj):
        """Display VAT percentage."""
        vat_percent = obj.vat_percentage * Decimal("100")
        return f"{vat_percent:.0f}%"

    get_vat_display.short_description = "VAT"

    def get_readable_categories(self, obj):
        return ", ".join(obj.get_categories)

    get_readable_categories.short_description = "Categories"

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        if db_field.name == "categories":
            kwargs["queryset"] = ProductCategory.objects.order_by("name")
        return super().formfield_for_manytomany(db_field, request, **kwargs)


class HolidayFeeFilter(admin.SimpleListFilter):
    title = _("Have holiday_fee")
    parameter_name = "have_holiday_fee"

    def lookups(self, request, model_admin):
        return [
            ("yes", _("Yes")),
            ("no", _("No")),
        ]

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.filter(holiday_fee__gt=0)
        elif self.value() == "no":
            return queryset.filter(holiday_fee=0)
        return queryset



class FamilyProductInline(admin.StackedInline):
    """
    The versions of a card (filling × size × storage), edited on the card's own page:
    price, weight, VAT, text and photos of every version without opening each product.
    """

    model = Product
    fk_name = "family"
    form = FamilyProductForm
    formset = FamilyProductFormSet
    extra = 0
    show_change_link = True
    verbose_name = "Variation"
    verbose_name_plural = "Variations of this product (one per filling × size × storage)"
    fieldsets = (
        (
            None,
            {
                "fields": (
                    ("filling", "size", "storage"),
                    "name",
                    ("base_price", "weight", "vat", "ships_by_post", "active"),
                    "available_for",
                    "description",
                    "remove_photos",
                    "new_photos",
                )
            },
        ),
    )

    def get_extra(self, request, obj=None, **kwargs):
        # A new card opens with its first version ready to fill in.
        return 1 if obj is None else 0


@admin.register(ProductFamily)
class ProductFamilyAdmin(TranslationAdminMixin, admin.ModelAdmin):
    """
    The one place to set up a storefront card: the card (title, shelf, text, photo) and
    every version under it (fillings, sizes, frozen / ready) with price, text and photos.
    """

    form = ProductFamilyAdminForm
    list_display = ["name", "get_product_count", "get_active_count", "get_category_names", "promo_group", "sold_quantity"]
    search_fields = ["name"]
    filter_horizontal = ["categories", "frozen_categories"]
    autocomplete_fields = ["default_product"]
    readonly_fields = ["image_preview", "sold_quantity", "sold_orders_count", "created_at"]
    inlines = [FamilyProductInline]
    fieldsets = (
        (
            "Card",
            {
                "fields": ("name", "categories", "frozen_categories", "filling_label", "size_label"),
                "description": (
                    "What customers see as one tile. Add the versions (fillings, sizes, "
                    "frozen / ready) in the section below, on this same page."
                ),
            },
        ),
        (
            "Card text and photo",
            {
                "fields": (
                    "description",
                    "image_preview",
                    "image_file",
                    "image_url",
                    "clear_image",
                ),
                "description": (
                    "Shown when a version has no text or photo of its own."
                ),
            },
        ),
        (
            "More",
            {
                "classes": ("collapse",),
                "fields": (
                    "promo_group",
                    "default_product",
                    "sold_quantity",
                    "sold_orders_count",
                    "created_at",
                ),
            },
        ),
    )

    class Media:
        css = {"all": ("admin/css/product_image_inline.css", "admin/css/family_card_editor.css")}
        js = ("admin/js/prevent_double_submit.js", "admin/js/family_card_editor.js")

    @admin.display(description="Card photo")
    def image_preview(self, obj):
        # Same square, centre-cropped frame as the shop.
        url = obj.image_url if obj and obj.pk else ""
        if not url:
            return "No photo yet"
        return format_html(
            '<div class="product-photo-preview"><img src="{}" alt=""></div>', url
        )

    def save_formset(self, request, form, formset, change):
        super().save_formset(request, form, formset, change)
        # Photos are applied once every version has its id.
        if formset.model is not Product:
            return
        for version_form in formset.forms:
            if (
                version_form.instance.pk
                and hasattr(version_form, "apply_photos")
                and version_form.is_valid()
                and not version_form.cleaned_data.get("DELETE")
                and version_form.has_changed()
            ):
                for problem in version_form.apply_photos():
                    self.message_user(
                        request,
                        f"{version_form.instance.name}: {problem}",
                        level=messages.WARNING,
                    )

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related(
            "products", "categories", "frozen_categories"
        )

    @admin.display(description="Products")
    def get_product_count(self, obj):
        return len(obj.products.all())

    @admin.display(description="Active")
    def get_active_count(self, obj):
        return sum(1 for p in obj.products.all() if p.active)

    @admin.display(description="Shelf")
    def get_category_names(self, obj):
        names = ", ".join(sorted(c.name for c in obj.categories.all()))
        frozen = sorted(c.name for c in obj.frozen_categories.all())
        return f"{names} (frozen: {', '.join(frozen)})" if frozen else names

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        from api.services.product_families import sync_family_categories
        from api.signals import invalidate_category_list_caches, invalidate_product_list_caches

        sync_family_categories(form.instance)
        invalidate_category_list_caches()
        invalidate_product_list_caches()

@admin.register(HolidayEvent)
class HolidayEventAdmin(TranslationAdminMixin, admin.ModelAdmin):
    """Christmas / New Year: tick Active to open holiday ordering on the website."""

    list_display = [
        "get_label",
        "theme",
        "surcharge_percent",
        "delivery_window_label",
        "active",
        "get_orders_count",
    ]
    list_editable = ["active"]
    list_display_links = ["get_label"]
    fields = ["name", "theme", "surcharge_percent", "delivery_window_label", "active"]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_orders_count=Count("orders"))

    @admin.display(description="Holiday", ordering="name")
    def get_label(self, obj):
        return obj.label

    @admin.display(description="Orders", ordering="_orders_count")
    def get_orders_count(self, obj):
        return getattr(obj, "_orders_count", 0)


@admin.register(ProductCategory)
class ProductCategoryAdmin(TranslationAdminMixin, admin.ModelAdmin):
    form = ProductCategoryAdminForm
    list_display = ["name", "description", "image_preview_list", "products_count"]
    search_fields = ["name"]
    ordering = ["name"]
    readonly_fields = ["image_preview", "products_inline"]
    fields = [
        "name",
        "description",
        "image_preview",
        "image_file",
        "image_url",
        "clear_image",
        "products_inline",
    ]

    class Media:
        js = ("admin/js/prevent_double_submit.js",)

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.prefetch_related("products")

    def products_count(self, obj):
        return obj.products.count()

    products_count.short_description = "Products"

    def image_preview(self, obj):
        if obj and obj.image_url:
            return format_html(
                '<img src="{}" style="max-width: 200px; max-height: 200px; '
                'object-fit: contain; border: 1px solid #ddd; border-radius: 4px;" />',
                obj.image_url,
            )
        return "No image yet"

    image_preview.short_description = "Current image"

    def image_preview_list(self, obj):
        if obj.image_url:
            return format_html(
                '<img src="{}" style="max-width: 48px; max-height: 48px; '
                'object-fit: cover; border-radius: 4px;" />',
                obj.image_url,
            )
        return "—"

    image_preview_list.short_description = "Image"

    def products_inline(self, obj):
        """
        Vertical list of products in this category, linking to each product's admin page.
        """
        if not obj.pk:
            return "-"

        products = obj.products.all().order_by("name")
        if not products.exists():
            return "No products in this category."

        links = format_html_join(
            "\n",
            '<li style="margin: 0 0 4px 0;">'
            '<a href="{}" style="text-decoration: underline;">{}</a>'
            "</li>",
            (
                (reverse("admin:api_product_change", args=[p.pk]), escape(p.name))
                for p in products
            ),
        )

        return format_html(
            '<ul style="margin: 0; padding-left: 18px; list-style: disc;">{}</ul>',
            links,
        )

    products_inline.short_description = "Products"


@admin.register(CategoryGroup)
class CategoryGroupAdmin(TranslationAdminMixin, admin.ModelAdmin):
    form = CategoryGroupAdminForm
    list_display = [
        "name",
        "storage_filter",
        "ships_by_post",
        "description",
        "image_preview_list",
        "categories_count",
    ]
    search_fields = ["name", "description"]
    ordering = ["name"]
    filter_horizontal = ["categories"]
    readonly_fields = ["image_preview"]
    fields = [
        "name",
        "description",
        "storage_filter",
        "ships_by_post",
        "image_preview",
        "image_file",
        "image_url",
        "clear_image",
        "categories",
    ]

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("categories")

    def categories_count(self, obj):
        return obj.categories.count()

    categories_count.short_description = "Categories"

    def image_preview(self, obj):
        if obj and obj.image_url:
            return format_html(
                '<img src="{}" style="max-width: 200px; max-height: 200px; '
                'object-fit: contain; border: 1px solid #ddd; border-radius: 4px;" />',
                obj.image_url,
            )
        return "No image yet"

    image_preview.short_description = "Current image"

    def image_preview_list(self, obj):
        if obj.image_url:
            return format_html(
                '<img src="{}" style="max-width: 48px; max-height: 48px; '
                'object-fit: cover; border-radius: 4px;" />',
                obj.image_url,
            )
        return "—"

    image_preview_list.short_description = "Image"


class CartItemInline(admin.TabularInline):
    model = CartItem
    extra = 0
    fields = ["product", "quantity", "added_date"]
    readonly_fields = ["added_date"]
    autocomplete_fields = ["product"]


@admin.register(Cart)
class CartAdmin(admin.ModelAdmin):
    list_display = ["user", "total_items", "total_price", "created_at", "updated_at"]
    list_filter = ["created_at", "updated_at"]
    search_fields = ["user__name", "user__email"]
    readonly_fields = ["created_at", "updated_at", "total_items", "total_price"]
    inlines = [CartItemInline]

    class Media:
        js = ("admin/js/prevent_double_submit.js",)

    def total_items(self, obj):
        return obj.total_items

    total_items.short_description = "Total Items"

    def total_price(self, obj):
        return f"£{obj.total_price:.2f}"

    total_price.short_description = "Total Price"


@admin.register(CartItem)
class CartItemAdmin(admin.ModelAdmin):
    list_display = ["cart", "product", "quantity", "get_total_price", "added_date"]
    list_filter = ["added_date"]
    search_fields = ["cart__user__name", "product__name"]
    readonly_fields = ["added_date", "get_total_price"]
    autocomplete_fields = ["cart", "product"]

    class Media:
        js = ("admin/js/prevent_double_submit.js",)

    def get_total_price(self, obj):
        return f"£{obj.get_total_price():.2f}"

    get_total_price.short_description = "Total Price"


class ReviewTypeFilter(admin.SimpleListFilter):
    """Filter the review list by type: Product reviews vs General shop reviews."""

    title = "review type"
    parameter_name = "review_type"

    def lookups(self, request, model_admin):
        return [
            ("product", "Product reviews"),
            ("shop", "Shop reviews"),
        ]

    def queryset(self, request, queryset):
        if self.value() == "product":
            return queryset.filter(product__isnull=False)
        if self.value() == "shop":
            return queryset.filter(product__isnull=True)
        return queryset


@admin.register(ProductReview)
class ReviewAdmin(admin.ModelAdmin):
    list_display = [
        "id",
        "review_type",
        "user",
        "product",
        "rating",
        "get_rating_display",
        "title",
        "comment_preview",
        "photo_count",
        "is_approved",
        "is_featured",
        "created_at",
    ]
    list_display_links = ["id"]
    list_filter = [
        ReviewTypeFilter,
        "rating",
        "is_approved",
        "is_featured",
        "created_at",
    ]
    list_editable = ["is_approved", "is_featured"]
    search_fields = [
        "user__email",
        "user__name",
        "comment",
        "title",
        "product__name",
    ]
    readonly_fields = ["created_at", "updated_at"]
    autocomplete_fields = ["product", "user"]
    ordering = ["-created_at"]
    date_hierarchy = "created_at"
    actions = ["mark_approved", "mark_not_approved", "mark_featured", "remove_featured"]
    inlines = [ReviewImageInline]

    class Media:
        js = ("admin/js/prevent_double_submit.js",)

    # ── List columns ───────────────────────────────────────────────────────

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("images")

    def review_type(self, obj):
        return "Product" if obj.product_id else "Shop"

    review_type.short_description = "Type"

    def get_rating_display(self, obj):
        stars = "★" * obj.rating + "☆" * (5 - obj.rating)
        return format_html('<span style="color: #f59e0b;">{}</span>', stars)

    get_rating_display.short_description = "Stars"

    def comment_preview(self, obj):
        if not obj.comment:
            return "—"
        preview = obj.comment[:60]
        if len(obj.comment) > 60:
            preview += "…"
        return preview

    comment_preview.short_description = "Comment"

    def photo_count(self, obj):
        return obj.images.count()

    photo_count.short_description = "Photos"

    # ── Actions ────────────────────────────────────────────────────────────

    @admin.action(description="✓ Mark selected reviews as approved")
    def mark_approved(self, request, queryset):
        updated = queryset.update(is_approved=True)
        self.message_user(request, f"{updated} review(s) marked as approved.")

    @admin.action(description="✗ Mark selected reviews as not approved")
    def mark_not_approved(self, request, queryset):
        updated = queryset.update(is_approved=False)
        self.message_user(request, f"{updated} review(s) marked as not approved.")

    @admin.action(description="★ Mark selected reviews as featured")
    def mark_featured(self, request, queryset):
        updated = queryset.update(is_featured=True)
        self.message_user(request, f"{updated} review(s) marked as featured.")

    @admin.action(description="☆ Remove featured status from selected reviews")
    def remove_featured(self, request, queryset):
        updated = queryset.update(is_featured=False)
        self.message_user(request, f"{updated} review(s) removed from featured.")


class WishlistItemInline(admin.TabularInline):
    model = WishlistItem
    extra = 0
    fields = ["product", "added_date"]
    readonly_fields = ["added_date"]
    autocomplete_fields = ["product"]


@admin.register(Wishlist)
class WishlistAdmin(admin.ModelAdmin):
    list_display = ["user", "total_items", "created_at", "updated_at"]
    list_filter = ["created_at", "updated_at"]
    search_fields = ["user__name", "user__email"]
    readonly_fields = ["created_at", "updated_at", "total_items"]
    inlines = [WishlistItemInline]

    class Media:
        js = ("admin/js/prevent_double_submit.js",)

    def total_items(self, obj):
        return obj.total_items

    total_items.short_description = "Total Items"


@admin.register(WishlistItem)
class WishlistItemAdmin(admin.ModelAdmin):
    list_display = ["wishlist", "product", "added_date"]
    list_filter = ["added_date"]
    search_fields = ["wishlist__user__name", "product__name"]
    readonly_fields = ["added_date"]
    autocomplete_fields = ["wishlist", "product"]

    class Media:
        js = ("admin/js/prevent_double_submit.js",)


class DateFilter(admin.SimpleListFilter):
    title = _("Delivery Date")
    parameter_name = "future_date"

    def lookups(self, request, model_admin):
        return [
            ("past 7 days", _("Past 7 days")),
            ("today", _("Today")),
            ("Next 7 days", _("Next 7 days")),
            ("Next 30 days", _("Next 30 days")),
        ]

    def queryset(self, request, queryset):
        today = date.today()
        if self.value() == "past 7 days":
            return queryset.filter(
                delivery_date__gte=today - timedelta(days=7), delivery_date__lte=today
            )
        elif self.value() == "today":
            return queryset.filter(delivery_date=today)
        elif self.value() == "Next 7 days":
            return queryset.filter(
                delivery_date__gte=today, delivery_date__lte=today + timedelta(days=7)
            )
        elif self.value() == "Next 30 days":
            return queryset.filter(
                delivery_date__gte=today, delivery_date__lte=today + timedelta(days=30)
            )
        return queryset


# Removed: get_s3_client and upload_invoice_to_s3 - now using unified functions from billing.models


@admin.action(description="Create Accounting Invoice + Upload PDF")
def create_and_upload_invoice(modeladmin, request, queryset):
    """
    Create accounting invoices (billing.Invoice) AND upload PDF invoices for selected orders with
    robust error handling,
    memory management, and optimization.

    Features:
    - Reuses font configuration to avoid repeated font subsetting
    - Processes orders in chunks to prevent memory exhaustion
    - Comprehensive error handling with detailed feedback
    - Database transactions for atomicity
    - Retry logic for S3 uploads
    - Memory management with garbage collection
    - Optimized PDF generation settings
    - Progress tracking and validation
    - Immutable accounting invoice snapshot creation (billing.Invoice + line items)
    """
    import gc
    import logging
    import time

    from django.db import transaction

    # Count orders for progress tracking
    order_count = queryset.count()
    if order_count == 0:
        modeladmin.message_user(request, "No orders selected.", level=messages.WARNING)
        return

    # Estimate processing time (roughly 2-3 seconds per order)
    estimated_time = order_count * 2.5
    logger = logging.getLogger(__name__)
    logger.info(
        f"Starting creation and uploading of {order_count} order(s), "
        f"approximate time {estimated_time:.1f} seconds"
    )

    # Optimize queryset to avoid N+1 queries
    optimized_queryset = (
        queryset.select_related("customer", "customer__profile", "address")
        .prefetch_related("items", "items__product")
        .order_by("id")
    )

    # Optimize chunk size based on order count for better throughput
    # Larger chunks = better throughput, but need to balance memory
    if order_count > 50:
        chunk_size = 20  # Larger chunks for big batches
    elif order_count > 20:
        chunk_size = 15
    else:
        chunk_size = min(10, order_count)  # Smaller chunks for small batches

    success_count = 0
    error_count = 0
    errors = []
    start_time = time.time()

    # Process orders in chunks
    for chunk_idx, i in enumerate(range(0, order_count, chunk_size), 1):
        chunk_orders = list(optimized_queryset[i : i + chunk_size])

        for order in chunk_orders:
            try:
                # Validate order has required data
                if not order.customer:
                    raise ValueError(f"Order {order.id} has no customer")

                # Use database transaction for atomicity
                with transaction.atomic():
                    invoice = create_invoice(order=order, request=request)

                    # Backward compat: keep the Order.invoice_link in sync for existing UI/code paths
                    if (
                        invoice.invoice_link
                        and order.invoice_link != invoice.invoice_link
                    ):
                        order.invoice_link = invoice.invoice_link
                        order.save(update_fields=["invoice_link"])

                    success_count += 1

                    # Small delay to prevent overwhelming WeasyPrint and reduce crash risk
                    time.sleep(0.1)

            except Exception as e:
                error_count += 1
                error_msg = f"Order {order.id}: {str(e)}"
                errors.append(error_msg)
                logger.error(error_msg, exc_info=True)
                # Continue processing other orders even if one fails
                continue

        # Clean up chunk data and force garbage collection
        del chunk_orders
        gc.collect()

    # Prepare user feedback message
    elapsed_time = time.time() - start_time

    if success_count == order_count:
        message = (
            f"Successfully created and uploaded {success_count} invoice(s) "
            f"in {elapsed_time:.1f} seconds."
        )
        logger.info(message)
        modeladmin.message_user(request, message, level=messages.SUCCESS)
    elif success_count > 0:
        message = (
            f"Created and uploaded {success_count} invoice(s) successfully, "
            f"but {error_count} failed. "
            f"Time taken: {elapsed_time:.1f} seconds."
        )
        logger.info(message)
        modeladmin.message_user(request, message, level=messages.WARNING)

        # Show detailed errors (limit to first 10 to avoid overwhelming UI)
        error_display = "\n".join(errors[:10])
        if len(errors) > 10:
            error_display += f"\n... and {len(errors) - 10} more errors."
        modeladmin.message_user(
            request,
            f"Errors:\n{error_display}",
            level=messages.ERROR,
        )
    else:
        message = (
            f"Failed to create any invoices. {error_count} error(s) occurred. "
            f"Time taken: {elapsed_time:.1f} seconds."
        )
        logger.error(message)
        modeladmin.message_user(request, message, level=messages.ERROR)

        # Show all errors if all failed
        error_display = "\n".join(errors[:20])
        if len(errors) > 20:
            error_display += f"\n... and {len(errors) - 20} more errors."
        modeladmin.message_user(
            request,
            f"Errors:\n{error_display}",
            level=messages.ERROR,
        )


@admin.action(description="Mark selected orders as Pending")
def mark_orders_pending(modeladmin, request, queryset):
    from api.services.product_sales import bulk_set_order_status

    updated = bulk_set_order_status(queryset, "pending")
    modeladmin.message_user(
        request,
        f"{updated} order(s) marked as pending.",
        level=messages.SUCCESS,
    )


@admin.action(description="Mark selected orders as Paid")
def mark_orders_paid(modeladmin, request, queryset):
    from billing.models import Invoice
    from django.utils import timezone

    from api.services.product_sales import bulk_set_order_status

    updated = bulk_set_order_status(queryset, "paid")

    # Update related invoices to mark them as paid
    invoice_updated = 0
    for order in queryset.prefetch_related("invoices"):
        # Get the latest invoice for this order
        try:
            invoice = order.invoices.latest("created_at")
        except Invoice.DoesNotExist:
            invoice = None
        if invoice and invoice.status != Invoice.Status.PAID:
            invoice.amount_paid = invoice.total_amount
            invoice.status = Invoice.Status.PAID
            invoice.paid_at = timezone.now()
            invoice.save(update_fields=["amount_paid", "status", "paid_at"])
            invoice_updated += 1

    message = f"{updated} order(s) marked as paid."
    if invoice_updated > 0:
        message += f" {invoice_updated} invoice(s) updated."

    modeladmin.message_user(
        request,
        message,
        level=messages.SUCCESS,
    )


@admin.action(description="Mark selected orders as Cancelled")
def mark_orders_cancelled(modeladmin, request, queryset):
    """
    Cancel selected orders using the same workflow as a manual status change:

    - Credit note for the latest invoice when one exists and is not yet voided
    - ``set_order_status(..., "cancelled")`` → shipping signal cancels Sendcloud / Shipment
    """
    import logging

    from api.services.order_cancellation import cancel_order

    logger = logging.getLogger(__name__)

    success_count = 0
    skipped_count = 0
    credit_note_count = 0
    error_count = 0
    errors = []

    optimized_queryset = queryset.prefetch_related(
        "invoices", "invoices__credit_note"
    ).order_by("id")

    for order in optimized_queryset:
        if order.status == "cancelled":
            skipped_count += 1
            continue
        try:
            result = cancel_order(order, request=request)
            if result.skipped_already_cancelled:
                skipped_count += 1
                continue
            success_count += 1
            if result.credit_note_created:
                credit_note_count += 1
        except Exception as exc:
            error_count += 1
            error_msg = f"Order #{order.id}: {exc}"
            errors.append(error_msg)
            logger.error(error_msg, exc_info=True)

    if success_count > 0:
        message = f"{success_count} order(s) marked as cancelled."
        if credit_note_count > 0:
            message += f" {credit_note_count} credit note(s) issued."
        modeladmin.message_user(request, message, level=messages.SUCCESS)

    if skipped_count > 0:
        modeladmin.message_user(
            request,
            f"{skipped_count} order(s) already cancelled — skipped.",
            level=messages.WARNING,
        )

    if error_count > 0:
        error_display = "\n".join(errors[:10])
        if len(errors) > 10:
            error_display += f"\n... and {len(errors) - 10} more errors."
        modeladmin.message_user(
            request,
            f"Failed to cancel {error_count} order(s):\n{error_display}",
            level=messages.ERROR,
        )


@admin.action(description="Mark selected orders as Ready to ship")
def mark_orders_ready_to_ship(modeladmin, request, queryset):
    from api.services.order_ready_to_ship import complete_ready_to_ship_prerequisites
    from api.services.product_sales import set_order_status

    updated = 0
    skipped = 0
    errors = []

    queryset = queryset.prefetch_related("items__product")

    for order in queryset:
        if order.status == "ready_to_ship":
            skipped += 1
            continue
        try:
            result = complete_ready_to_ship_prerequisites(order)
        except Exception as exc:
            errors.append(
                f"Order #{order.pk} was not marked ready to ship: {exc}"
            )
            continue
        if not result.ok:
            errors.append(result.message)
            continue
        try:
            set_order_status(order, "ready_to_ship")
        except Exception as exc:
            errors.append(
                f"Order #{order.pk} was not marked ready to ship: {exc}"
            )
        else:
            updated += 1

    if updated:
        modeladmin.message_user(
            request,
            f"{updated} order(s) marked as ready to ship.",
            level=messages.SUCCESS,
        )
    if skipped:
        modeladmin.message_user(
            request,
            f"{skipped} order(s) already ready to ship — skipped.",
            level=messages.WARNING,
        )
    if errors:
        error_display = "\n".join(errors[:10])
        if len(errors) > 10:
            error_display += f"\n... and {len(errors) - 10} more errors."
        modeladmin.message_user(
            request,
            f"Could not mark {len(errors)} order(s) ready to ship:\n{error_display}",
            level=messages.ERROR,
        )


@admin.action(description="Create Credit Note")
def create_credit_note_for_invoices(modeladmin, request, queryset):
    """
    Create credit notes for invoices of selected orders.
    For each order, creates a credit note for the latest invoice (if it exists and doesn't already have one).
    This will void the invoices.
    """
    import logging

    logger = logging.getLogger(__name__)

    success_count = 0
    error_count = 0
    skipped_count = 0
    errors = []
    warnings = []

    # Optimize queryset to avoid N+1 queries
    optimized_queryset = queryset.prefetch_related(
        "invoices", "invoices__credit_note"
    ).order_by("id")

    for order in optimized_queryset:
        try:
            # Get the latest invoice for this order
            try:
                invoice = order.invoices.latest("created_at")
            except Invoice.DoesNotExist:
                warnings.append(f"Order #{order.id}: No invoice found. Skipped.")
                skipped_count += 1
                continue

            # Check if invoice already has a credit note
            try:
                existing_credit_note = invoice.credit_note
                if existing_credit_note:
                    warnings.append(
                        f"Order #{order.id}: Invoice #{invoice.invoice_number} already has "
                        f"Credit Note #{existing_credit_note.credit_note_number}. Skipped."
                    )
                    skipped_count += 1
                    continue
            except CreditNote.DoesNotExist:
                pass

            # Create credit note using unified function, then cancel via shared workflow
            credit_note = create_credit_note(
                invoice=invoice,
                reason="Information about the order has been changed",
                request=request,
            )

            from api.services.order_cancellation import cancel_order

            cancel_order(
                order,
                request=request,
                reason="Information about the order has been changed",
                issue_credit_note=False,
            )

            success_count += 1
            logger.info(
                f"Created credit note #{credit_note.credit_note_number} "
                f"for invoice #{invoice.invoice_number} (order #{order.id})"
            )

        except Exception as e:
            error_count += 1
            error_msg = f"Order #{order.id}: {str(e)}"
            errors.append(error_msg)
            logger.error(error_msg, exc_info=True)

    # Display results
    if success_count > 0:
        modeladmin.message_user(
            request,
            f"Successfully created {success_count} credit note(s).",
            level=messages.SUCCESS,
        )

    if warnings:
        warning_display = "\n".join(warnings[:10])
        if len(warnings) > 10:
            warning_display += f"\n... and {len(warnings) - 10} more warnings."
        modeladmin.message_user(
            request,
            f"Warnings:\n{warning_display}",
            level=messages.WARNING,
        )

    if error_count > 0:
        error_display = "\n".join(errors[:10])
        if len(errors) > 10:
            error_display += f"\n... and {len(errors) - 10} more errors."
        modeladmin.message_user(
            request,
            f"Failed to create {error_count} credit note(s):\n{error_display}",
            level=messages.ERROR,
        )


@admin.action(description="Issue Credit Note & Create New Invoice")
def create_credit_note_and_new_invoice(modeladmin, request, queryset):
    """
    For orders with existing invoices:
    1. Creates a credit note for the existing invoice (voids it)
    2. Creates a new invoice for the order

    For orders without invoices:
    - Creates a new invoice directly

    This action is useful for correcting invoices or reissuing them.
    """
    import gc
    import logging
    import time

    from billing.models import Invoice
    from django.db import transaction
    from django.utils import timezone

    logger = logging.getLogger(__name__)

    success_count = 0
    error_count = 0
    skipped_count = 0
    credit_note_count = 0
    errors = []
    warnings = []

    # Optimize queryset to avoid N+1 queries
    optimized_queryset = (
        queryset.select_related("customer", "customer__profile", "address")
        .prefetch_related(
            "items", "items__product", "invoices", "invoices__credit_note"
        )
        .order_by("id")
    )

    for order in optimized_queryset:
        try:
            with transaction.atomic():
                # Step 1: If order has an invoice, void it and create credit note
                # Get the latest (most recent) invoice for this order
                try:
                    existing_invoice = order.invoices.latest("created_at")
                except Invoice.DoesNotExist:
                    existing_invoice = None

                if existing_invoice:
                    # Check if invoice already has a credit note
                    try:
                        existing_credit_note = existing_invoice.credit_note
                        if existing_credit_note:
                            warnings.append(
                                f"Order #{order.id}: Invoice #{existing_invoice.invoice_number} "
                                f"already has Credit Note #{existing_credit_note.credit_note_number}. "
                                f"Skipping credit note creation."
                            )
                        else:
                            # Create credit note for existing invoice (this automatically voids the invoice)
                            credit_note = create_credit_note(
                                invoice=existing_invoice,
                                reason="Information about the order has been changed",
                                request=request,
                            )
                            credit_note_count += 1
                    except CreditNote.DoesNotExist:
                        # No credit note exists, create one
                        credit_note = create_credit_note(
                            invoice=existing_invoice,
                            reason="Information about the order has been changed",
                            request=request,
                        )
                        credit_note_count += 1

                # Step 2: Create new invoice for the order
                # The old invoice remains linked (voided, with credit note)
                # Since we changed to ForeignKey, we can have multiple invoices per order
                new_invoice = create_invoice(order=order, request=request)

                # Update order's invoice_link for backward compatibility
                if (
                    new_invoice.invoice_link
                    and order.invoice_link != new_invoice.invoice_link
                ):
                    order.invoice_link = new_invoice.invoice_link
                    order.save(update_fields=["invoice_link"])

                success_count += 1

                # Small delay to prevent overwhelming WeasyPrint
                time.sleep(0.1)

        except Exception as e:
            error_count += 1
            error_msg = f"Order #{order.id}: {str(e)}"
            errors.append(error_msg)
            logger.error(error_msg, exc_info=True)
            continue

    # Force garbage collection after processing
    gc.collect()

    # Build result messages
    if success_count > 0:
        message_parts = [f"Successfully processed {success_count} order(s)."]
        if credit_note_count > 0:
            message_parts.append(
                f"{credit_note_count} credit note(s) created and {success_count} new invoice(s) issued."
            )
        else:
            message_parts.append(f"{success_count} new invoice(s) created.")

        modeladmin.message_user(
            request,
            " ".join(message_parts),
            level=messages.SUCCESS,
        )

    if warnings:
        warning_display = "\n".join(warnings[:5])
        if len(warnings) > 5:
            warning_display += f"\n... and {len(warnings) - 5} more warnings."
        modeladmin.message_user(
            request,
            f"Warnings:\n{warning_display}",
            level=messages.WARNING,
        )

    if error_count > 0:
        error_display = "\n".join(errors[:10])
        if len(errors) > 10:
            error_display += f"\n... and {len(errors) - 10} more errors."
        modeladmin.message_user(
            request,
            f"Failed to process {error_count} order(s):\n{error_display}",
            level=messages.ERROR,
        )


@admin.action(description="Get the total income")
def calculate_sum(modeladmin, request, queryset):
    total_sum = sum(order.total_price for order in queryset)
    modeladmin.message_user(
        request,
        f"The sum of selected orders is {total_sum}",
        level=messages.SUCCESS,
    )


@admin.action(description="Get the total items purchased")
def calculate_total_items(modeladmin, request, queryset):
    total_items = sum(order.total_items for order in queryset)
    modeladmin.message_user(
        request,
        f"The total number of items purchased is {total_items}",
        level=messages.SUCCESS,
    )


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    form = OrderItemInlineForm
    formset = OrderItemInlineFormSet
    min_num = 1
    extra = 1
    readonly_fields = ["get_total_price"]
    fields = ["product", "quantity", "get_total_price"]
    autocomplete_fields = ["product"]

    def get_product_name(self, obj):
        """
        Display the stored historical item name (what was actually ordered),
        or current product name if no historical name is stored.
        """
        if obj:
            # Show stored historical name if available, otherwise current product name
            if obj.item_name:
                return obj.item_name
            elif obj.product:
                return obj.product.name
            else:
                return "Deleted product"
        return "-"

    get_product_name.short_description = "Item Name (Ordered)"

    def get_total_price(self, obj):
        """
        Calculate total price using stored price if product is deleted.
        """
        if obj:
            total = obj.get_total_price()
            if total != "":
                return f"£{total:.2f}"
        return "£0.00"

    get_total_price.short_description = "Total Price"


class OrderShipmentInline(admin.StackedInline):
    """Single :class:`~shipping.models.Shipment` row (tracking + label + Sendcloud ids)."""

    model = Shipment
    fk_name = "order"
    extra = 0
    can_delete = False
    verbose_name = "Shipment / shipping"
    verbose_name_plural = "Shipment / shipping"
    readonly_fields = [
        "shipment_admin_link",
        "status",
        "shipping_method_id",
        "retry_count",
        "last_error",
        "provider_summary",
        "stored_tracking_url_ro",
        "sendcloud_tracking_url_display",
        "provider_label_link",
        "label_link",
        "sendcloud_inputs",
        "created_at",
        "updated_at",
    ]
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "shipment_admin_link",
                    "provider_summary",
                    "status",
                    "sendcloud_tracking_url_display",
                    "label_link",
                    "last_error",
                    "retry_count",
                ),
            },
        ),
    )

    @admin.display(description="Shipment record")
    def shipment_admin_link(self, obj: Shipment) -> str:
        if not obj or not obj.pk:
            return format_html(
                '<span class="help">Save the order to create the shipment row.</span>'
            )
        url = reverse("admin:shipping_shipment_change", args=[obj.pk])
        return format_html(
            '<a href="{}">Open shipment #{} (full admin)</a>',
            url,
            obj.pk,
        )

    @admin.display(description="Provider parcel (stored)")
    def provider_summary(self, obj: Shipment) -> str:
        if not obj or not obj.pk:
            return "—"
        if not obj.sendcloud_parcel_id:
            return format_html(
                '<span class="help">No parcel id yet — shipment not announced at Sendcloud.</span>'
            )
        bits = [
            f"<strong>Parcel ID</strong>: {escape(str(obj.sendcloud_parcel_id))}",
            f"<strong>Tracking</strong>: {escape(obj.shipping_tracking_number or '—')}",
            f"<strong>Carrier</strong>: {escape(self.chosen_shipping_method_display or '—')}",
        ]
        return format_html("<br>".join(bits))
    
    
    @admin.display(description="Tracking URL (resolved)")
    def sendcloud_tracking_url_display(self, obj: Shipment) -> str:
        if not obj or not obj.pk:
            return "—"
        if not obj.sendcloud_parcel_id:
            return "—"
        return _tracking_url_link_html(obj.get_tracking_url())

    @admin.display(description="Label PDF (S3)")
    def label_link(self, obj: Shipment) -> str:
        if not obj or not obj.pk:
            return "—"
        if not (obj.label_s3_key or "").strip():
            return format_html(
                '<span class="help">No file in S3 yet — use “Retry label download” on the '
                "Shipment after the parcel exists.</span>"
            )
        try:
            download_url = obj.get_presigned_label_url()
        except (ValidationError, Exception):
            return format_html(
                '<span class="help">Label key set but URL could not be generated '
                "(check AWS credentials / bucket).</span>"
            )
        pdf_url = reverse("admin:shipping_shipment_label_pdf", args=[obj.pk])
        return format_html(
            '<a href="{}" target="_blank" rel="noopener noreferrer">Download</a>'
            "&nbsp;&nbsp;"
            '<a href="#" class="button js-shipment-label-print" data-pdf-url="{}">Print</a>',
            download_url,
            pdf_url,
        )


class InvoiceInline(admin.TabularInline):
    """Simple tabular inline for displaying invoices with links."""

    model = Invoice
    fk_name = "order"
    extra = 0
    can_delete = False
    ordering = ["created_at"]  # Show oldest invoices first
    fields = ["invoice_info"]
    readonly_fields = ["invoice_info"]
    verbose_name = "Document"
    verbose_name_plural = "Documents"

    def get_queryset(self, request):
        """Customize queryset if needed."""
        qs = super().get_queryset(request)
        return qs.select_related("order")

    def invoice_info(self, obj):
        """Display invoice number, status, view details link, and download link.
        Also displays credit note if it exists."""
        if not obj:
            return "-"

        invoice_url = reverse("admin:billing_invoice_change", args=[obj.pk])
        status_badge = self._get_status_badge(obj.status, "invoice")

        # Build the display: Invoice#4 VOID View Details 📄 Download
        invoice_parts = [
            format_html("<strong>Invoice#{}</strong>", obj.invoice_number),
            status_badge,
        ]

        # Add View Details link
        invoice_parts.append(
            format_html(
                '<a href="{}" style="color: #417690; text-decoration: none;">View Details</a>',
                invoice_url,
            )
        )

        # Add Download link if PDF exists
        if obj.invoice_link:
            try:
                pdf_url = obj.get_presigned_invoice_url(expires_in=300)
                invoice_parts.append(
                    format_html(
                        '<a href="{}" target="_blank" style="color: #417690; text-decoration: none; margin-left: 4px;">📄 Download</a>',
                        pdf_url,
                    )
                )
            except Exception:
                pass

        invoice_html = format_html(" ".join(str(p) for p in invoice_parts))

        # Check for credit note
        try:
            credit_note = obj.credit_note
            if credit_note:
                credit_note_url = reverse(
                    "admin:billing_creditnote_change", args=[credit_note.pk]
                )
                credit_status_badge = self._get_status_badge(
                    credit_note.status, "credit_note"
                )

                # Build credit note display: Credit Note#2 ISSUED View Details 📄 Download
                credit_parts = [
                    format_html(
                        '<strong style="color: #dc3545;">Credit Note#{}</strong>',
                        credit_note.credit_note_number,
                    ),
                    credit_status_badge,
                ]

                # Add View Details link
                credit_parts.append(
                    format_html(
                        '<a href="{}" style="color: #dc3545; text-decoration: none;">View Details</a>',
                        credit_note_url,
                    )
                )

                # Add Download link if PDF exists
                if credit_note.credit_note_link:
                    try:
                        credit_pdf_url = credit_note.get_presigned_credit_note_url(
                            expires_in=300
                        )
                        credit_parts.append(
                            format_html(
                                '<a href="{}" target="_blank" style="color: #dc3545; text-decoration: none; margin-left: 4px;">📄 Download</a>',
                                credit_pdf_url,
                            )
                        )
                    except Exception:
                        pass

                credit_html = format_html(" ".join(str(p) for p in credit_parts))
                # Return both invoice and credit note, separated by a line break
                return format_html(
                    '<div>{}</div><div style="margin-top: 4px; padding-left: 20px;">{}</div>',
                    invoice_html,
                    credit_html,
                )
        except CreditNote.DoesNotExist:
            pass

        return invoice_html

    invoice_info.short_description = "Invoice"

    def _get_status_badge(self, status, doc_type):
        """Helper to create status badges for invoices and credit notes."""
        colors = {
            "ISSUED": "#17a2b8",  # blue
            "PART_PAID": "#ffc107",  # yellow
            "PAID": "#28a745",  # green
            "VOID": "#dc3545",  # red
            "APPLIED": "#6c757d",  # gray
        }
        color = colors.get(status, "#6c757d")
        return format_html(
            '<span style="background-color: {}; color: white; padding: 2px 6px; '
            'border-radius: 3px; font-size: 10px; font-weight: 600;">{}</span>',
            color,
            status,
        )


def retry_shipment_creation(modeladmin, request, queryset):
    """
    Admin action to retry shipment creation for selected orders.
    """
    import logging

    from shipping.models import Shipment
    from shipping.order_shipping import OrderShippingService
    from shipping.sendcloud_shipping import ShippingService

    logger = logging.getLogger(__name__)
    shipping_service = ShippingService()

    success_count = 0
    failed_count = 0
    skipped_count = 0

    for order in queryset:
        details = getattr(order, "shipping_details", None)
        if not order.is_home_delivery:
            if order.status not in ("paid", "ready_to_ship"):
                skipped_count += 1
                continue
            sh = Shipment.objects.filter(order=order).first()
            if not sh:
                skipped_count += 1
                continue
            if sh.is_label_fully_stored():
                skipped_count += 1
                continue
            try:
                if OrderShippingService.schedule_sendcloud_task(sh.pk):
                    success_count += 1
                    logger.info(
                        "Retry: Queued Sendcloud task for post shipment %s (order %s)",
                        sh.pk,
                        order.id,
                    )
                else:
                    skipped_count += 1
            except Exception as e:
                failed_count += 1
                logger.error(
                    f"Retry: Exception queueing post shipment for order {order.id}: {e}",
                    exc_info=True,
                )
            continue

        # Home delivery: require paid
        if order.status != "paid":
            skipped_count += 1
            continue

        # Skip home-delivery orders without shipping method
        if not details or not details.shipping_method_id:
            skipped_count += 1
            continue

        try:
            result = shipping_service.create_shipment_for_order(order)
            if result.get("success"):
                success_count += 1
                logger.info(
                    f"Retry: Successfully created shipment for order {order.id}"
                )
            else:
                failed_count += 1
                logger.warning(
                    f"Retry: Failed to create shipment for order {order.id}: {result.get('error')}"
                )
        except Exception as e:
            failed_count += 1
            logger.error(
                f"Retry: Exception creating shipment for order {order.id}: {e}",
                exc_info=True,
            )

    # Show feedback message
    messages = []
    if success_count > 0:
        messages.append(f"{success_count} shipment(s) created successfully")
    if failed_count > 0:
        messages.append(f"{failed_count} shipment(s) failed")
    if skipped_count > 0:
        messages.append(
            f"{skipped_count} order(s) skipped (not paid or no shipping method)"
        )

    modeladmin.message_user(request, ". ".join(messages))


retry_shipment_creation.short_description = (
    "Retry shipment creation for selected orders"
)


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    form = OrderAdminForm
    change_form_template = "admin/api/order/change_form.html"
    change_list_template = "admin/api/order/change_list.html"

    class Media:
        js = (
            "admin/js/order_filters_cleaner.js",
            "admin/js/prevent_double_submit.js",
        )

    # Class-level font configuration cache (reused across all PDF exports)
    # This significantly reduces font processing time
    _font_config = None
    _font_cache_dir = None

    @classmethod
    def _get_font_config(cls):
        """Get or create shared FontConfiguration with persistent cache."""
        if cls._font_config is None:
            import logging
            from pathlib import Path

            from weasyprint.text.fonts import FontConfiguration

            # Setup persistent font cache directory
            cache_dir = Path("/tmp/weasyprint_cache")
            cache_dir.mkdir(parents=True, exist_ok=True)

            cls._font_cache_dir = cache_dir
            cls._font_config = FontConfiguration()

        return cls._font_config, cls._font_cache_dir

    actions = [
        # create_and_upload_invoice,
        create_credit_note_and_new_invoice,
        mark_orders_paid,
        mark_orders_ready_to_ship,
        mark_orders_cancelled,
        # mark_orders_pending,
        calculate_sum,
        calculate_total_items,
        create_credit_note_for_invoices,
        # retry_shipment_creation,
        "export_orders_pdf",
        # "food_summary_excel",
        "food_summary_csv",
        "export_vat_summary_file",
    ]

    list_display = [
        "id",
        "delivery_date",
        "get_occasion",
        "customer_name",
        "customer_phone",
        "customer_address",
        "notes",
        "get_total_items",
        "get_total_price",
        "status",
        "get_invoice",
        "get_matched_transaction_link",
    ]
    list_display_links = ["id", "delivery_date", "customer_name"]
    list_filter = [
        DateFilter,
        "status",
        "holiday_event",
        HolidayFeeFilter,
    ]
    list_editable = ["status"]
    search_fields = [
        "customer__name",
        "customer__profile__phone",
        "customer__email",
    ]
    ordering = ["-id"]
    date_hierarchy = "delivery_date"
    inlines = [OrderItemInline]
    autocomplete_fields = ["customer"]

    def get_inlines(self, request, obj):
        """Conditionally include inlines based on order state."""
        inlines = [OrderItemInline]
        # Only show invoices/documents for existing orders (not when creating new)
        if obj:
            inlines.append(InvoiceInline)
            # Only show shipping details for orders that are NOT home delivery
            if not obj.is_home_delivery:
                inlines.append(OrderShipmentInline)
        return inlines

    def get_fields(self, request, obj=None):
        fields = [
            "customer",
            "notes",
            "status",
            "delivery_date",
            "delivery_date_order_id",
        ]
        if obj:
            fields += [
                "source",
                "customer_phone",
                "customer_address",
                "created_at",
                "get_total_items",
                "get_holiday_fee_amount",
                "get_total_price",
                "get_invoice",
                "get_matched_transaction_link",
                "is_home_delivery",
            ]
            if not request.user.has_perm("account.change_customuser"):
                return fields[0].replace("customer", "customer_name")
        fields += [
            "delivery_fee_manual",
            "delivery_fee",
            "holiday_fee",
            "holiday_event",
            "discount",
            "promo_discount",
            "bill_use_delivery_address",
            "bill_company_name",
            "bill_contact_name",
            "bill_address_line",
            "bill_address_line2",
            "bill_city",
            "bill_postal_code",
        ]
        return fields

    def get_readonly_fields(self, request, obj=None):
        readonly = [
            "created_at",
            "source",
            "customer_name",
            "customer_phone",
            "customer_address",
            "get_total_items",
            "get_holiday_fee_amount",
            "get_total_price",
            "get_invoice",
            "get_matched_transaction_link",
            # Shipping fields are read-only (managed by system)
            "get_shipping_tracking_link",
            "get_shipping_label_link",
            "delivery_date_order_id",
            # Recalculated from Jerky ProductCategory membership on order save.
            "promo_discount",
        ]
        return readonly  # Admins can edit customer, status, notes

    def get_queryset(self, request):
        self.request = request  # Save request for later use
        qs = super().get_queryset(request)
        # Prefetch invoices and their credit notes to avoid N+1 queries
        # Also prefetch order items and products for efficient product search
        return qs.select_related(
            "customer",
            "customer__profile",
            "holiday_event",
        ).prefetch_related(
            "invoices",
            "invoices__credit_note",
            "items",
            "items__product",
        )

    def get_search_results(self, request, queryset, search_term):
        """
        Override search to include product search and order total price.
        Searches customer, product names, historical item names, and order price.

        For product / line-item text: every significant word in the search must appear
        on the *same* order line (product name or stored item_name), so e.g. searching
        "buns stuffed cabbage" does not match an order that only has "Pies stuffed with cabbage".
        """
        if not search_term:
            return super().get_search_results(request, queryset, search_term)

        search_stripped = search_term.strip()

        # Significant words (len > 1), same tokenization as product search below.
        terms = [t.strip() for t in search_term.split() if len(t.strip()) > 1]

        # Customer: each term must match at least one contact field (AND across terms).
        # This avoids pie-only orders matching because e.g. "bun" appeared only as a
        # substring in a name like "Bunny" when using icontains on the full phrase or
        # a single OR'd field.
        customer_fields = [
            "customer__name",
            "customer__profile__phone",
            "customer__email",
        ]
        customer_q = Q()
        if terms:
            for idx, term in enumerate(terms):
                pat = whole_word_regex_pattern(term)
                term_q = Q()
                for field in customer_fields:
                    term_q |= Q(**{f"{field}__iregex": pat})
                customer_q = term_q if idx == 0 else customer_q & term_q
        else:
            for field in customer_fields:
                customer_q |= Q(**{f"{field}__icontains": search_stripped})

        # Product / line text: every word must appear in the *same* line's searchable
        # label. When a product FK exists, use only catalog product__name (do not merge
        # with item_name — a polluted or edited item_name could mention other products
        # like "buns" on a pie line). When product is NULL (deleted), fall back to
        # stored item_name snapshot.
        empty_str = Value("", output_field=CharField())
        line_items_match = OrderItem.objects.filter(order_id=OuterRef("pk")).annotate(
            _line_text=Case(
                When(
                    product__isnull=False,
                    then=F("product__name"),
                ),
                default=Coalesce(F("item_name"), empty_str),
                output_field=CharField(),
            )
        )
        if terms:
            for term in terms:
                line_items_match = line_items_match.filter(
                    _line_text__iregex=whole_word_regex_pattern(term)
                )
        else:
            line_items_match = line_items_match.filter(
                _line_text__icontains=search_stripped
            )

        product_q = Q(Exists(line_items_match))

        combined_q = customer_q | product_q

        # If search term is numeric, also search by order total price
        try:
            price_value = Decimal(search_stripped)
            price_value = round(price_value, 2)
            # Annotate with computed total (sum_price * (1 + holiday_fee/100) + delivery_fee - discount)
            # Product.price is a property (base_price + holiday_fee); use DB fields in ORM
            sum_price_expr = Sum(
                ExpressionWrapper(
                    Coalesce(
                        F("items__item_price"),
                        F("items__product__base_price") + F("items__product__holiday_fee"),
                    )
                    * F("items__quantity"),
                    output_field=DecimalField(),
                ),
                default=Decimal("0"),
            )
            total_price_expr = Round(
                ExpressionWrapper(
                    F("_sum_price") * (Value(1) + F("holiday_fee") / Value(100))
                    + F("delivery_fee")
                    - F("discount"),
                    output_field=DecimalField(),
                ),
                2,
            )
            queryset = queryset.annotate(_sum_price=sum_price_expr).annotate(
                _total_price=total_price_expr
            )
            combined_q = combined_q | Q(_total_price=price_value)
        except (InvalidOperation, ValueError, TypeError):
            # Not a valid number; skip price search
            pass

        queryset = queryset.filter(combined_q).distinct()
        return queryset, True

    def _is_single_date_filtered(self, request):
        """
        Check if a specific single date is filtered (not a date range).
        Returns True if:
        - DateFilter is set to "today"
        - date_hierarchy has all three parameters (year, month, day)
        """
        # Check DateFilter parameter
        date_filter_value = request.GET.get("future_date")
        if date_filter_value == "today":
            return True

        # Check date_hierarchy parameters (delivery_date__year, delivery_date__month, delivery_date__day)
        # If all three are present, it's a specific date
        year = request.GET.get("delivery_date__year")
        month = request.GET.get("delivery_date__month")
        day = request.GET.get("delivery_date__day")

        if year and month and day:
            return True

        return False

    def get_list_display(self, request):
        """
        Dynamically show delivery_date_order_id instead of id when a specific date is filtered.
        Show id for wider date ranges.
        """
        list_display = list(super().get_list_display(request))

        is_single_date = self._is_single_date_filtered(request)

        # If single date is filtered, replace 'id' with 'delivery_date_order_id'
        if is_single_date:
            if "id" in list_display:
                id_index = list_display.index("id")
                list_display[id_index] = "delivery_date_order_id"
        else:
            # For wider ranges, ensure 'id' is shown (it's already in the default list_display)
            if "delivery_date_order_id" in list_display:
                delivery_id_index = list_display.index("delivery_date_order_id")
                list_display[delivery_id_index] = "id"

        return list_display

    def get_list_display_links(self, request, list_display):
        """
        Dynamically update list_display_links based on whether we're showing id or delivery_date_order_id.
        """
        links = list(super().get_list_display_links(request, list_display))

        is_single_date = self._is_single_date_filtered(request)

        # Replace 'id' with 'delivery_date_order_id' in links if single date is filtered
        if is_single_date:
            links = [
                "delivery_date_order_id" if link == "id" else link for link in links
            ]

        return links

    def get_ordering(self, request):
        """
        Sort by delivery_date_order_id (descending) when a specific date is filtered.
        Otherwise use default ordering.
        """
        is_single_date = self._is_single_date_filtered(request)

        if is_single_date:
            # Sort by delivery_date_order_id descending (last to first)
            return ["-delivery_date_order_id"]

        # Default ordering
        return super().get_ordering(request) or ["-id"]

    def customer_name(self, obj):
        if not obj.customer:
            return "No Customer"
        display = obj.customer.get_display_name() or "No Customer"
        request = getattr(self, "request", None)
        if request and request.user.has_perm("account.change_customuser"):
            url = reverse("admin:account_customuser_change", args=[obj.customer.id])
            return format_html('<a href="{}">{}</a>', url, display)
        return display

    customer_name.short_description = "Customer"

    def customer_phone(self, obj):
        phone = None
        if obj.customer and obj.customer.profile:
            phone = obj.customer.profile.phone
        if not phone or not phone.strip():
            return "No Phone"
        # Support multiple numbers separated by '+'; show original text with tel: links
        result = _phone_display_with_links(phone)
        return result if result else phone.strip()

    def get_total_price(self, obj):
        return obj.total_price

    get_total_price.short_description = "Total Price"

    def get_total_items(self, obj):
        return obj.total_items

    get_total_items.short_description = "Total Items"

    def get_holiday_fee_amount(self, obj):
        """Display holiday fee in actual money value, only if holiday_fee > 0."""
        if obj.holiday_fee > 0:
            return f"{obj.holiday_fee_amount:.2f}"
        return "-"

    get_holiday_fee_amount.short_description = "Holiday Fee (£)"

    @admin.display(description="Occasion", ordering="holiday_event")
    def get_occasion(self, obj):
        event = obj.holiday_event
        if event is None:
            return "-"
        return format_html(
            '<span style="display:inline-block;padding:2px 8px;border-radius:999px;'
            'background:{};color:#fff;font-weight:600;white-space:nowrap">{}</span>',
            "#1f5135" if event.theme == HolidayEvent.Theme.CHRISTMAS else "#1e2a4a",
            event.label,
        )

    def get_shipping_status_display(self, obj):
        """Display :class:`~shipping.models.Shipment` pipeline status with color coding."""
        details = getattr(obj, "shipping_details", None)
        if not details or not details.status:
            if obj.status == "ready_to_ship" and not obj.is_home_delivery:
                return format_html('<span style="color: orange;">⏳ Pending</span>')
            if obj.status == "paid" and details and details.shipping_method_id:
                return format_html('<span style="color: orange;">⏳ Pending</span>')
            return "-"

        status_colors = {
            Shipment.Status.DRAFT: "gray",
            Shipment.Status.PENDING: "orange",
            Shipment.Status.QUEUED: "orange",
            Shipment.Status.CREATING: "orange",
            Shipment.Status.LABEL_DOWNLOAD_PENDING: "blue",
            Shipment.Status.LABEL_DOWNLOAD_FAILED: "red",
            Shipment.Status.LABEL_READY: "green",
            Shipment.Status.FAILED_RETRYABLE: "red",
            Shipment.Status.FAILED_FINAL: "darkred",
            Shipment.Status.CANCELLED: "gray",
        }

        status_icons = {
            Shipment.Status.DRAFT: "◯",
            Shipment.Status.PENDING: "⏳",
            Shipment.Status.QUEUED: "⏳",
            Shipment.Status.CREATING: "⏳",
            Shipment.Status.LABEL_DOWNLOAD_PENDING: "📄",
            Shipment.Status.LABEL_DOWNLOAD_FAILED: "❌",
            Shipment.Status.LABEL_READY: "✅",
            Shipment.Status.FAILED_RETRYABLE: "❌",
            Shipment.Status.FAILED_FINAL: "⛔",
            Shipment.Status.CANCELLED: "—",
        }

        st = details.status
        color = status_colors.get(st, "gray")
        icon = status_icons.get(st, "")
        label = details.get_status_display()

        return format_html('<span style="color: {};">{} {}</span>', color, icon, label)

    get_shipping_status_display.short_description = "Shipping Status"

    def get_shipping_tracking_link(self, obj):
        """Display tracking number as clickable link if available."""
        details = getattr(obj, "shipping_details", None)
        if details and details.shipping_tracking_number:
            if details.shipping_tracking_url:
                return format_html(
                    '<a href="{}" target="_blank">{}</a>',
                    details.shipping_tracking_url,
                    details.shipping_tracking_number,
                )
            return details.shipping_tracking_number
        return "-"

    get_shipping_tracking_link.short_description = "Tracking Number"

    def get_shipping_label_link(self, obj):
        """Display label download link if available."""
        details = getattr(obj, "shipping_details", None)
        if details and details.provider_label_url:
            return format_html(
                '<a href="{}" target="_blank" class="button">📄 Download Label</a>',
                details.provider_label_url,
            )
        return "-"

    get_shipping_label_link.short_description = "Shipping Label"

    def message_user(
        self, request, message, level=messages.INFO, extra_tags="", fail_silently=False
    ):
        # list_editable still counts skipped ready-to-ship rows as "changed";
        # suppress that success flash when we intentionally did not save.
        if (
            getattr(request, "_ready_to_ship_had_skip", False)
            and level == messages.SUCCESS
            and "changed successfully" in str(message).lower()
        ):
            return
        return super().message_user(
            request,
            message,
            level=level,
            extra_tags=extra_tags,
            fail_silently=fail_silently,
        )

    def log_change(self, request, object, message):
        if getattr(request, "_ready_to_ship_save_skipped", False):
            # Skip audit log for the row we did not persist; keep had_skip for
            # message_user so the changelist success flash can be suppressed.
            request._ready_to_ship_save_skipped = False
            return
        return super().log_change(request, object, message)

    def save_model(self, request, obj, form, change):
        """
        Save the order without calculating delivery fees here to avoid double save.

        Note: The Order.save() method will automatically handle:
        - Auto-assignment of delivery_date_order_id for new orders
        - Reassignment of delivery_date_order_id when delivery_date changes
        This happens automatically when super().save_model() calls obj.save()
        """
        # Don't calculate delivery fees in save_model to prevent double save
        # This will be handled in save_related after inlines are processed
        # Delivery date order ID reassignment is handled in Order.save() method

        # Track status transitions for invoice / address freeze / cancellation side-effects
        status_changed_to_paid = False
        status_changed = False
        previous_status = None
        if change and "status" in form.changed_data and obj.pk:
            previous_status = (
                Order.objects.filter(pk=obj.pk).values_list("status", flat=True).first()
            )
            status_changed = previous_status != obj.status
            status_changed_to_paid = obj.status == "paid"

        status_changed_to_cancelled = (
            status_changed and obj.status == "cancelled"
        )
        status_changed_to_ready_to_ship = (
            status_changed and obj.status == "ready_to_ship"
        )
        # list_editable / change form safety net: never let ready-to-ship failures
        # raise out of admin (that becomes a 500). Skip the save and show the error.
        if status_changed_to_ready_to_ship and previous_status != "ready_to_ship":
            from api.services.order_ready_to_ship import (
                complete_ready_to_ship_prerequisites,
            )

            try:
                result = complete_ready_to_ship_prerequisites(obj)
                error_message = result.message if not result.ok else None
            except Exception as exc:
                error_message = (
                    f"Order #{obj.pk} was not marked ready to ship: {exc}"
                )
            if error_message:
                obj.status = previous_status
                form.instance.status = previous_status
                self.message_user(request, error_message, level=messages.ERROR)
                request._ready_to_ship_save_skipped = True
                request._ready_to_ship_had_skip = True
                return

        if not change:
            obj.source = Order.Source.ADMIN

        use_delivery = form.cleaned_data.get("bill_use_delivery_address", True)
        if use_delivery:
            obj.billing_address = None
        else:
            customer = form.cleaned_data.get("customer") or obj.customer
            if customer:
                profile, _ = Profile.objects.get_or_create(user=customer)
                upsert_profile_billing_address(
                    profile,
                    {
                        "company_name": form.cleaned_data.get("bill_company_name"),
                        "contact_name": form.cleaned_data.get("bill_contact_name"),
                        "address_line": form.cleaned_data.get("bill_address_line"),
                        "address_line2": form.cleaned_data.get("bill_address_line2"),
                        "city": form.cleaned_data.get("bill_city"),
                        "postal_code": form.cleaned_data.get("bill_postal_code"),
                    },
                )
                profile.save(update_fields=["billing_address"])
            # Keep order billing detached while unfrozen; freeze statuses copy
            # from the profile via sync_order_address_freeze_for_status.
            obj.billing_address = None

        try:
            super().save_model(request, obj, form, change)
        except ValidationError as exc:
            # Final safety net if Order.save rejects ready_to_ship.
            if hasattr(exc, "message_dict") and "status" in exc.message_dict:
                msg = "; ".join(str(m) for m in exc.message_dict["status"])
            else:
                msg = "; ".join(str(m) for m in exc.messages)
            if previous_status is not None:
                obj.status = previous_status
                form.instance.status = previous_status
            self.message_user(request, msg, level=messages.ERROR)
            request._ready_to_ship_save_skipped = True
            request._ready_to_ship_had_skip = True
            return

        # Update related invoice when order status changes to "paid"
        if status_changed_to_paid:
            self._update_invoice_to_paid(obj)

        # Freeze/release order address from customer according to current status.
        from api.services.order_address_snapshot import (
            sync_order_address_freeze_for_status,
        )

        sync_order_address_freeze_for_status(obj)

        # Credit note when transitioning to cancelled (shipment cancel runs via post_save)
        if status_changed_to_cancelled and previous_status != "cancelled":
            from api.services.order_cancellation import issue_credit_note_if_needed

            issue_credit_note_if_needed(obj, request=request)

    def _update_invoice_to_paid(self, order):
        """
        Update the related invoice when order status changes to "paid".
        Sets amount_paid to total_amount, status to PAID, and paid_at to now.
        """
        from billing.models import Invoice
        from django.utils import timezone

        # Get the latest invoice for this order
        try:
            invoice = order.invoices.latest("created_at")
        except Invoice.DoesNotExist:
            invoice = None
        if invoice and invoice.status != Invoice.Status.PAID:
            invoice.amount_paid = invoice.total_amount
            invoice.status = Invoice.Status.PAID
            invoice.paid_at = timezone.now()
            invoice.save(update_fields=["amount_paid", "status", "paid_at"])

    def save_formset(self, request, form, formset, change):
        """
        Save order items. Validation for duplicates is handled by OrderItemInlineFormSet.
        """
        if formset.model is OrderItem:
            # Validation happens in formset.clean(), so if we get here, it's valid
            instances = formset.save(commit=False)

            with transaction.atomic():
                for instance in instances:
                    if not instance.product or not instance.quantity:
                        continue
                    instance.order = form.instance
                    instance.save()

                # Handle deleted items
                for obj in formset.deleted_objects:
                    obj.delete()
        else:
            # For other formsets, use default behavior
            super().save_formset(request, form, formset, change)

    def save_related(self, request, form, formsets, change):
        """Calculate delivery fields after saving inlines and save only once."""
        super().save_related(request, form, formsets, change)
        order = form.instance

        from api.services.promotions import apply_promo_to_order

        apply_promo_to_order(order)

        # Only calculate delivery fees if not manually set
        if not order.delivery_fee_manual:
            compute_source = []
            for i in order.items.select_related("product").prefetch_related(
                "product__categories"
            ):
                row = {"product": i.product, "quantity": i.quantity}
                tp = i.get_total_price()
                if tp != "":
                    row["line_total"] = tp
                compute_source.append(row)

            is_home_delivery, delivery_fee = (
                order.calculate_delivery_fee_and_home_status_from_items(compute_source)
            )

            if (
                order.is_home_delivery != is_home_delivery
                or order.delivery_fee != delivery_fee
            ):
                order.is_home_delivery = is_home_delivery
                order.delivery_fee = delivery_fee
                order.save(update_fields=["is_home_delivery", "delivery_fee"])

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "customer":
            kwargs["queryset"] = CustomUser.objects.filter(is_staff=False)
            if not request.user.has_perm("account.change_customuser"):
                kwargs["disabled"] = True
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def get_invoice(self, obj):
        """
        Display invoice download link if exists, otherwise show "Create invoice" button.
        """
        from billing.models import Invoice

        # Get the latest invoice for this order
        try:
            invoice = obj.invoices.latest("created_at")
        except Invoice.DoesNotExist:
            invoice = None
        if invoice and getattr(invoice, "invoice_link", ""):
            try:
                url = invoice.get_presigned_invoice_url(expires_in=300)
                return format_html(
                    '<a href="{}" target="_blank" class="button" style="background-color: #28a745; color: white; padding: 5px 10px; text-decoration: none; border-radius: 3px;">Download</a>',
                    url,
                )
            except Exception:
                # fallback below
                pass

        # Check for backward compat (old Order.invoice_link)
        if invoice is None and obj.invoice_link:
            try:
                from backend.file_storage import file_url

                url = file_url(obj.invoice_link, expires_in=300)
                return format_html(
                    '<a href="{}" target="_blank" class="button" style="background-color: #28a745; color: white; padding: 5px 10px; text-decoration: none; border-radius: 3px;">Download</a>',
                    url,
                )
            except Exception:
                pass

        # No invoice exists - show "Create invoice" button
        create_url = reverse(
            "admin:api_order_create_invoice", kwargs={"order_id": obj.id}
        )
        return format_html(
            '<a href="{}" class="button" style="background-color: #417690; color: white; padding: 5px 10px; text-decoration: none; border-radius: 3px;">Create</a>',
            create_url,
        )

    get_invoice.short_description = "Invoice"

    def get_matched_transaction_link(self, obj):
        """Link to the bank transaction if this order is matched in reconciliation."""
        if not obj or not obj.pk:
            return ""
        from reconciliation.models import BankTransaction

        txns = obj.bank_transactions.filter(
            match_status=BankTransaction.MatchStatus.MATCHED
        ).order_by("-matched_at")[:5]
        if not txns:
            return ""
        links = []
        for txn in txns:
            url = reverse(
                "admin:reconciliation_banktransaction_change", args=[txn.id]
            )
            links.append(
                format_html(
                    '<a href="{}">Txn #{}</a>',
                    url,
                    txn.id,
                )
            )
        return mark_safe(", ".join(str(link) for link in links)) if links else ""

    get_matched_transaction_link.short_description = "Transaction"

    def get_invoices_and_credit_notes(self, obj):
        """
        Display all invoices and credit notes linked to this order.
        Shows all invoices (oldest to newest) and their credit notes (if exist).
        Includes inline PDF viewers for each document.
        """
        from billing.models import CreditNote, Invoice

        items = []

        # Get all invoices for this order, ordered by creation date (oldest first)
        invoices = obj.invoices.all().order_by("created_at")

        for invoice in invoices:
            invoice_url = reverse("admin:billing_invoice_change", args=[invoice.pk])
            status_badge = self._get_status_badge(invoice.status, "invoice")

            # Try to get PDF link and embed viewer
            pdf_section = ""
            if invoice.invoice_link:
                try:
                    pdf_url = invoice.get_presigned_invoice_url(expires_in=300)
                    pdf_section = format_html(
                        '<div style="margin-top: 8px; margin-bottom: 16px;">'
                        '<a href="{}" target="_blank" style="color: #417690; text-decoration: none; margin-right: 8px;" title="Download PDF">📄 Download</a>'
                        '<iframe src="{}" style="width: 100%; height: 600px; border: 1px solid #ddd; border-radius: 4px;" title="Invoice PDF"></iframe>'
                        "</div>",
                        pdf_url,
                        pdf_url,
                    )
                except Exception:
                    pass

            items.append(
                format_html(
                    '<div style="margin-bottom: 16px; padding: 8px; background-color: #f9f9f9; border-radius: 4px;">'
                    '<div style="margin-bottom: 8px; padding: 4px 0;">'
                    "<strong>Invoice #{}</strong> {} {}"
                    "</div>"
                    "{}"
                    "</div>",
                    invoice.invoice_number,
                    status_badge,
                    format_html(
                        '<a href="{}" style="margin-left: 8px;">View Details</a>',
                        invoice_url,
                    ),
                    pdf_section,
                )
            )

            # Check for credit note on this invoice
            try:
                credit_note = invoice.credit_note
                credit_note_url = reverse(
                    "admin:billing_creditnote_change", args=[credit_note.pk]
                )
                credit_status_badge = self._get_status_badge(
                    credit_note.status, "credit_note"
                )

                credit_pdf_section = ""
                if credit_note.credit_note_link:
                    try:
                        credit_pdf_url = credit_note.get_presigned_credit_note_url(
                            expires_in=300
                        )
                        credit_pdf_section = format_html(
                            '<div style="margin-top: 8px; margin-bottom: 16px;">'
                            '<a href="{}" target="_blank" style="color: #dc3545; text-decoration: none; margin-right: 8px;" title="Download PDF">📄 Download</a>'
                            '<iframe src="{}" style="width: 100%; height: 600px; border: 1px solid #dc3545; border-radius: 4px;" title="Credit Note PDF"></iframe>'
                            "</div>",
                            credit_pdf_url,
                            credit_pdf_url,
                        )
                    except Exception:
                        pass

                items.append(
                    format_html(
                        '<div style="margin-bottom: 16px; margin-left: 20px; padding: 8px; background-color: #fff5f5; border-left: 3px solid #dc3545; border-radius: 4px;">'
                        '<div style="margin-bottom: 8px; padding: 4px 0; color: #dc3545;">'
                        "↳ <strong>Credit Note #{}</strong> {} {}"
                        "</div>"
                        "{}"
                        "</div>",
                        credit_note.credit_note_number,
                        credit_status_badge,
                        format_html(
                            '<a href="{}" style="margin-left: 8px;">View Details</a>',
                            credit_note_url,
                        ),
                        credit_pdf_section,
                    )
                )
            except CreditNote.DoesNotExist:
                pass

        if not items:
            return format_html(
                '<span style="color: #999; font-style: italic;">No invoices or credit notes</span>'
            )

        return format_html(
            '<div style="line-height: 1.8;">{}</div>', format_html("".join(items))
        )

    get_invoices_and_credit_notes.short_description = "Invoices & Credit Notes"

    def _get_status_badge(self, status, doc_type):
        """Helper to create status badges for invoices and credit notes."""
        colors = {
            "ISSUED": "#17a2b8",  # blue
            "PART_PAID": "#ffc107",  # yellow
            "PAID": "#28a745",  # green
            "VOID": "#dc3545",  # red
            "APPLIED": "#6c757d",  # gray
        }
        color = colors.get(status, "#6c757d")
        return format_html(
            '<span style="background-color: {}; color: white; padding: 2px 6px; '
            'border-radius: 3px; font-size: 10px; font-weight: 600;">{}</span>',
            color,
            status,
        )

    def get_urls(self):
        """Add custom URLs for order admin tools."""
        urls = super().get_urls()
        custom_urls = [
            path(
                "payment-statement/",
                self.admin_site.admin_view(self.payment_statement_view),
                name="api_order_payment_statement",
            ),
            path(
                "customer-billing/<int:customer_id>/",
                self.admin_site.admin_view(self.customer_billing_json),
                name="api_order_customer_billing",
            ),
            path(
                "<int:order_id>/create-invoice/",
                self.admin_site.admin_view(self.create_invoice_view),
                name="api_order_create_invoice",
            ),
        ]
        return custom_urls + urls

    def payment_statement_view(self, request):
        """
        Dedicated admin page: select an inclusive date range and download
        a Payment Statement PDF or CSV of paid invoices.
        """
        from billing.forms import PaymentStatementForm
        from billing.services.payment_statement import (
            PaymentStatementError,
            build_payment_statement,
            render_payment_statement_csv,
            render_payment_statement_pdf,
        )

        error_message = ""
        form = PaymentStatementForm(request.POST or None)

        if request.method == "POST" and form.is_valid():
            from_date = form.cleaned_data["from_date"]
            to_date = form.cleaned_data["to_date"]
            output_format = form.cleaned_data["output_format"]
            try:
                statement = build_payment_statement(from_date, to_date)
                filename_base = (
                    f"payment_statement_"
                    f"{from_date.isoformat()}_{to_date.isoformat()}"
                )
                if output_format == "csv":
                    content = render_payment_statement_csv(statement)
                    response = HttpResponse(
                        content, content_type="text/csv; charset=utf-8"
                    )
                    response["Content-Disposition"] = (
                        f'attachment; filename="{filename_base}.csv"'
                    )
                    return response

                base_url = request.build_absolute_uri("/")
                pdf_bytes = render_payment_statement_pdf(
                    statement, base_url=base_url
                )
                response = HttpResponse(pdf_bytes, content_type="application/pdf")
                response["Content-Disposition"] = (
                    f'attachment; filename="{filename_base}.pdf"'
                )
                return response
            except PaymentStatementError as exc:
                error_message = str(exc)
                messages.error(request, error_message)

        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "Generate Payment Statement",
            "form": form,
            "error_message": error_message,
            "timezone_name": getattr(settings, "TIME_ZONE", "Europe/London"),
        }
        return TemplateResponse(
            request,
            "admin/billing/payment_statement_form.html",
            context,
        )

    def customer_billing_json(self, request, customer_id):
        """
        Return a customer's billing preferences/address for order-create prefills.
        """
        if request.method != "GET":
            return JsonResponse({"error": "Method not allowed"}, status=405)
        if not (self.has_add_permission(request) or self.has_change_permission(request)):
            return JsonResponse({"error": "Forbidden"}, status=403)

        empty = {
            "bill_use_delivery_address": True,
            "company_name": "",
            "contact_name": "",
            "address_line": "",
            "address_line2": "",
            "city": "",
            "postal_code": "",
        }

        try:
            customer = (
                CustomUser.objects.select_related(
                    "profile",
                    "profile__billing_address",
                    "profile__address",
                ).get(pk=customer_id)
            )
        except CustomUser.DoesNotExist:
            return JsonResponse({"error": "Customer not found"}, status=404)

        profile = getattr(customer, "profile", None)
        if not profile:
            return JsonResponse(empty)

        fields = profile.billing_address_fields()
        return JsonResponse(
            {
                "bill_use_delivery_address": bool(profile.bill_use_delivery_address),
                "company_name": fields.get("company_name") or "",
                "contact_name": fields.get("contact_name") or "",
                "address_line": fields.get("address_line") or "",
                "address_line2": fields.get("address_line2") or "",
                "city": fields.get("city") or "",
                "postal_code": fields.get("postal_code") or "",
            }
        )

    def create_invoice_view(self, request, order_id):
        """
        Create invoice for a single order and redirect back to order list.
        """
        from django.db import transaction

        try:
            order = Order.objects.get(pk=order_id)
        except Order.DoesNotExist:
            self.message_user(
                request, f"Order {order_id} not found.", level=messages.ERROR
            )
            return HttpResponseRedirect(reverse("admin:api_order_changelist"))

        import logging

        logger = logging.getLogger(__name__)

        try:
            # Count existing invoices and get their IDs before creation
            existing_invoices = list(order.invoices.values_list("id", flat=True))
            existing_invoice_count = len(existing_invoices)

            logger.info(
                f"[ADMIN] Creating new invoice for order {order.id}. "
                f"Existing invoices: {existing_invoice_count} (IDs: {existing_invoices})"
            )

            # Create invoice using unified function (this has its own transaction)
            invoice = create_invoice(order=order, request=request)

            # Refresh order to get latest invoice count
            order.refresh_from_db()

            # Verify a new invoice was actually created
            new_invoices = list(order.invoices.values_list("id", flat=True))
            new_invoice_count = len(new_invoices)

            logger.info(
                f"[ADMIN] Invoice creation completed for order {order.id}. "
                f"New invoice count: {new_invoice_count} (IDs: {new_invoices}), "
                f"Invoice ID: {invoice.id}, Invoice Number: {invoice.invoice_number}"
            )

            if new_invoice_count <= existing_invoice_count:
                error_msg = (
                    f"Expected new invoice to be created, but invoice count did not increase. "
                    f"Before: {existing_invoice_count} (IDs: {existing_invoices}), "
                    f"After: {new_invoice_count} (IDs: {new_invoices})"
                )
                logger.error(f"[ADMIN] {error_msg}")
                raise ValueError(error_msg)

            if invoice.id in existing_invoices:
                error_msg = (
                    f"Created invoice ID {invoice.id} already existed before creation. "
                    f"This indicates the invoice was not actually created."
                )
                logger.error(f"[ADMIN] {error_msg}")
                raise ValueError(error_msg)

            # Verify invoice exists in database
            from billing.models import Invoice
            if not Invoice.objects.filter(pk=invoice.pk).exists():
                error_msg = (
                    f"Invoice {invoice.pk} was returned but does not exist in database."
                )
                logger.error(f"[ADMIN] {error_msg}")
                raise ValueError(error_msg)

            # Verify invoice is linked to the order
            invoice.refresh_from_db()
            if invoice.order_id != order.id:
                error_msg = f"Invoice {invoice.pk} is not linked to order {order.id} (linked to {invoice.order_id})"
                logger.error(f"[ADMIN] {error_msg}")
                raise ValueError(error_msg)

            # Double-check by querying invoices for this order
            order_invoices = list(order.invoices.values_list("id", flat=True))
            if invoice.id not in order_invoices:
                error_msg = (
                    f"Invoice {invoice.id} exists but is not in order.invoices. "
                    f"Order invoices: {order_invoices}"
                )
                logger.error(f"[ADMIN] {error_msg}")
                raise ValueError(error_msg)

            # Backward compat: keep the Order.invoice_link in sync
            if invoice.invoice_link and order.invoice_link != invoice.invoice_link:
                order.invoice_link = invoice.invoice_link
                order.save(update_fields=["invoice_link"])

            self.message_user(
                request,
                f"Invoice #{invoice.invoice_number} (ID: {invoice.id}) created successfully for Order #{order.id}. "
                f"Total invoices for this order: {new_invoice_count}.",
                level=messages.SUCCESS,
            )
        except Exception as e:
            import logging

            logger = logging.getLogger(__name__)
            logger.error(
                f"Failed to create invoice for order {order_id}: {str(e)}",
                exc_info=True,
            )
            self.message_user(
                request,
                f"Failed to create invoice: {str(e)}",
                level=messages.ERROR,
            )

        # Redirect back to order list or order detail page
        return HttpResponseRedirect(reverse("admin:api_order_changelist"))

    def export_orders_pdf(self, request, queryset):
        """
        Export selected orders to PDF with optimized memory usage and performance.

        Optimizations:
        - Efficient database queries with select_related/prefetch_related
        - Font caching to avoid repeated font subsetting
        - Chunked processing for large datasets (reduces memory usage)
        - Streaming response for very large exports
        - Memory-efficient PDF generation settings
        """
        import logging
        import time

        start_time = time.time()

        # Validate queryset
        order_count = queryset.count()
        if order_count == 0:
            self.message_user(request, "No orders selected.", level=messages.WARNING)
            return None

        # Estimate processing time (roughly 1-2 seconds per order for PDF export)
        estimated_time = order_count * 0.8
        logger = logging.getLogger(__name__)
        logger.info(
            f"Starting PDF creation for {order_count} order(s), "
            f"approximate time {estimated_time:.1f} seconds"
        )

        try:
            # Check for PDF merger availability
            try:
                from pypdf import PdfReader, PdfWriter

                pdf_merger_available = True
            except ImportError:
                pdf_merger_available = False
                if order_count > 50:
                    messages.warning(
                        request,
                        "Warning: pypdf not installed. Large exports may be slow. "
                        "Install pypdf for better performance: pip install pypdf",
                    )

            # Optimize queryset to avoid N+1 queries
            from django.db.models import Prefetch

            optimized_queryset = (
                queryset.select_related("customer", "customer__profile")
                .prefetch_related(
                    Prefetch(
                        "items",
                        queryset=OrderItem.objects.select_related("product"),
                        to_attr="prefetched_items",
                    )
                )
                .order_by("delivery_date", "id")
            )

            # Get shared font configuration
            font_config, cache_dir = self._get_font_config()

            # Generate filename
            filename = self._generate_pdf_filename(queryset, order_count)

            # Generate PDF
            response = self._generate_pdf_by_strategy(
                optimized_queryset=optimized_queryset,
                order_count=order_count,
                font_config=font_config,
                cache_dir=cache_dir,
                filename=filename,
                request=request,
                pdf_merger_available=pdf_merger_available,
            )

            # Show success message - stored in session, will show when user returns to admin page
            # elapsed_time = time.time() - start_time
            # self._show_pdf_success_message(request, order_count, elapsed_time)

            return response

        except Exception as e:
            # Log error and show user-friendly message
            import logging

            logger = logging.getLogger(__name__)
            elapsed_time = time.time() - start_time
            error_message = (
                f"Failed to create PDF after {elapsed_time:.1f} seconds: {str(e)}"
            )
            logger.error(error_message, exc_info=True)
            self.message_user(
                request,
                error_message,
                level=messages.ERROR,
            )
            return None

    def _generate_pdf_filename(self, queryset, order_count):
        """Generate appropriate filename for PDF export."""
        delivery_dates = queryset.values_list("delivery_date", flat=True).distinct()
        if len(delivery_dates) == 1:
            return f"{delivery_dates[0].strftime('%d-%b-%Y')}_Orders.pdf"
        return f"Orders_{order_count}_items.pdf"

    def _get_chunk_size(self, order_count):
        """Calculate optimal chunk size based on order count."""
        if order_count <= 50:
            return 50
        elif order_count <= 200:
            return 100
        elif order_count <= 500:
            return 150
        else:
            return 200

    def _generate_pdf_by_strategy(
        self,
        optimized_queryset,
        order_count,
        font_config,
        cache_dir,
        filename,
        request,
        pdf_merger_available,
    ):
        """
        Select and execute the appropriate PDF generation strategy.

        Returns:
            HttpResponse or StreamingHttpResponse
        """
        STREAMING_THRESHOLD = 100
        chunk_size = self._get_chunk_size(order_count)

        # Strategy 1: Single PDF (no merger available or small dataset)
        if not pdf_merger_available or order_count <= chunk_size:
            return self._generate_single_pdf(
                optimized_queryset, font_config, cache_dir, filename, request
            )

        # Strategy 2: Chunked and merged (medium datasets)
        if order_count <= STREAMING_THRESHOLD:
            return self._generate_chunked_pdf(
                optimized_queryset,
                order_count,
                chunk_size,
                font_config,
                cache_dir,
                filename,
                request,
            )

        # Strategy 3: Streaming (large datasets)
        return self._generate_streaming_pdf(
            optimized_queryset,
            order_count,
            chunk_size,
            font_config,
            cache_dir,
            filename,
            request,
        )

    def _show_pdf_success_message(self, request, order_count, elapsed_time):
        """Display success message after PDF generation."""
        import logging

        logger = logging.getLogger(__name__)
        message = f"Successfully created PDF with {order_count} order(s) in {elapsed_time:.1f} seconds."
        logger.info(message)
        # Store message in session - message_user handles this, but ensure it's called
        self.message_user(
            request,
            message,
            level=messages.SUCCESS,
        )

    def _generate_single_pdf(self, queryset, font_config, cache_dir, filename, request):
        """Generate PDF for small exports - fastest method."""
        import gc

        from weasyprint import HTML

        # Convert to list to evaluate prefetch
        orders_list = list(queryset)

        # Pre-process data
        for order in orders_list:
            if hasattr(order, "prefetched_items"):
                order._items_cache = order.prefetched_items
            order._cached_total_price = order.total_price

        html_string = render_to_string("orders.html", {"orders": orders_list})

        with tempfile.NamedTemporaryFile(delete=True, suffix=".pdf") as output:
            HTML(
                string=html_string,
                base_url=request.build_absolute_uri("/"),
            ).write_pdf(
                target=output.name,
                font_config=font_config,
                optimize_images=True,
                jpeg_quality=85,
                dpi=150,
                cache=cache_dir,
            )

            gc.collect()
            output.seek(0)
            pdf_content = output.read()

            response = HttpResponse(pdf_content, content_type="application/pdf")
            response["Content-Disposition"] = f'attachment; filename="{filename}"'

            del pdf_content, html_string, orders_list
            gc.collect()

            return response

    def _generate_chunked_pdf(
        self,
        queryset,
        order_count,
        chunk_size,
        font_config,
        cache_dir,
        filename,
        request,
    ):
        """Generate PDF in chunks and merge - memory efficient for medium exports."""
        import gc
        import os
        import shutil

        from pypdf import PdfReader, PdfWriter
        from weasyprint import HTML

        # Create temporary directory for chunk PDFs
        temp_dir = tempfile.mkdtemp()
        chunk_files = []

        try:
            # Optimize PDF settings for very large exports
            # Reduce DPI and quality for faster processing on large exports
            use_fast_mode = order_count > 500
            pdf_dpi = 120 if use_fast_mode else 150
            jpeg_quality = 75 if use_fast_mode else 85

            # Process orders in chunks
            total_chunks = (order_count + chunk_size - 1) // chunk_size
            for chunk_idx, i in enumerate(range(0, order_count, chunk_size), 1):
                chunk_orders = queryset[i : i + chunk_size]
                orders_list = list(chunk_orders)

                # Pre-process chunk data
                for order in orders_list:
                    if hasattr(order, "prefetched_items"):
                        order._items_cache = order.prefetched_items
                    order._cached_total_price = order.total_price

                # Generate HTML for chunk
                html_string = render_to_string("orders.html", {"orders": orders_list})

                # Generate PDF chunk with optimized settings
                chunk_file = os.path.join(temp_dir, f"chunk_{i}.pdf")
                HTML(
                    string=html_string,
                    base_url=request.build_absolute_uri("/"),
                ).write_pdf(
                    target=chunk_file,
                    font_config=font_config,
                    optimize_images=True,
                    jpeg_quality=jpeg_quality,
                    dpi=pdf_dpi,
                    cache=cache_dir,
                )

                chunk_files.append(chunk_file)

                # Clean up chunk data immediately
                del html_string, orders_list
                gc.collect()

            # Merge all PDF chunks using PdfWriter (pypdf 5.0+)
            # Optimize merging: read and append in one pass
            writer = PdfWriter()
            for chunk_file in chunk_files:
                with open(chunk_file, "rb") as f:
                    reader = PdfReader(f)
                    writer.append(reader)
                    # Close file immediately to free memory
                # Delete chunk file immediately after reading to save disk space
                if os.path.exists(chunk_file):
                    os.unlink(chunk_file)

            # Write merged PDF to temporary file
            with tempfile.NamedTemporaryFile(
                delete=False, suffix=".pdf", mode="wb"
            ) as merged_output:
                writer.write(merged_output)
                merged_output.flush()  # Ensure data is written

                # Read merged PDF
                with open(merged_output.name, "rb") as f:
                    pdf_content = f.read()

                # Clean up (chunk files already deleted during merge)
                os.unlink(merged_output.name)

            response = HttpResponse(pdf_content, content_type="application/pdf")
            response["Content-Disposition"] = f'attachment; filename="{filename}"'

            del pdf_content
            gc.collect()

            return response

        finally:
            # Cleanup temp directory
            if os.path.exists(temp_dir):
                shutil.rmtree(temp_dir, ignore_errors=True)

    def _generate_streaming_pdf(
        self,
        queryset,
        order_count,
        chunk_size,
        font_config,
        cache_dir,
        filename,
        request,
    ):
        """Generate and stream PDF chunks - most memory efficient for large exports."""
        import gc
        import os
        import shutil

        from django.http import StreamingHttpResponse
        from pypdf import PdfReader, PdfWriter
        from weasyprint import HTML

        def pdf_generator():
            """Generator that yields PDF chunks."""
            # Optimize PDF settings for very large exports
            use_fast_mode = order_count > 500
            pdf_dpi = 120 if use_fast_mode else 150
            jpeg_quality = 75 if use_fast_mode else 85

            temp_dir = tempfile.mkdtemp()
            chunk_files = []

            try:
                # Process first chunk
                first_chunk = queryset[0:chunk_size]
                orders_list = list(first_chunk)

                for order in orders_list:
                    if hasattr(order, "prefetched_items"):
                        order._items_cache = order.prefetched_items
                    order._cached_total_price = order.total_price

                html_string = render_to_string("orders.html", {"orders": orders_list})
                chunk_file = os.path.join(temp_dir, f"chunk_0.pdf")

                HTML(
                    string=html_string,
                    base_url=request.build_absolute_uri("/"),
                ).write_pdf(
                    target=chunk_file,
                    font_config=font_config,
                    optimize_images=True,
                    jpeg_quality=jpeg_quality,
                    dpi=pdf_dpi,
                    cache=cache_dir,
                )

                chunk_files.append(chunk_file)
                del html_string, orders_list
                gc.collect()

                # Process remaining chunks
                for i in range(chunk_size, order_count, chunk_size):
                    chunk_orders = queryset[i : i + chunk_size]
                    orders_list = list(chunk_orders)

                    for order in orders_list:
                        if hasattr(order, "prefetched_items"):
                            order._items_cache = order.prefetched_items
                        order._cached_total_price = order.total_price

                    html_string = render_to_string(
                        "orders.html", {"orders": orders_list}
                    )
                    chunk_file = os.path.join(temp_dir, f"chunk_{i}.pdf")

                    HTML(
                        string=html_string,
                        base_url=request.build_absolute_uri("/"),
                    ).write_pdf(
                        target=chunk_file,
                        font_config=font_config,
                        optimize_images=True,
                        jpeg_quality=jpeg_quality,
                        dpi=pdf_dpi,
                        cache=cache_dir,
                    )

                    chunk_files.append(chunk_file)
                    del html_string, orders_list
                    gc.collect()

                # Merge and stream using PdfWriter (pypdf 5.0+)
                # Optimize merging: read and append in one pass, delete immediately
                writer = PdfWriter()
                for chunk_file in chunk_files:
                    with open(chunk_file, "rb") as f:
                        reader = PdfReader(f)
                        writer.append(reader)
                    # Delete chunk file immediately after reading to save disk space
                    if os.path.exists(chunk_file):
                        os.unlink(chunk_file)

                with tempfile.NamedTemporaryFile(
                    delete=False, suffix=".pdf", mode="wb"
                ) as merged_output:
                    writer.write(merged_output)
                    merged_output.flush()  # Ensure data is written

                    # Stream the merged PDF in chunks
                    with open(merged_output.name, "rb") as f:
                        while True:
                            chunk = f.read(8192)  # 8KB chunks
                            if not chunk:
                                break
                            yield chunk

                    os.unlink(merged_output.name)

            finally:
                # Cleanup (chunk files already deleted during merge)
                if os.path.exists(temp_dir):
                    shutil.rmtree(temp_dir, ignore_errors=True)

        response = StreamingHttpResponse(
            pdf_generator(), content_type="application/pdf"
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response["Content-Type"] = "application/pdf"

        return response

    export_orders_pdf.short_description = "Export Selected Orders to PDF"

    def _build_food_summary_rows(self, queryset):
        """
        Aggregate order line quantities into frozen vs ready product lists.

        Frozen items are products with ``storage == "frozen"``; everything else is ready
        to eat.
        """
        from api.services.frozen_categories import product_has_frozen_category

        order_items = (
            OrderItem.objects.filter(order__in=queryset)
            .select_related("product")
        )

        frozen_summary = {}
        ready_summary = {}
        for item in order_items:
            product = item.product
            if not product:
                continue
            bucket = frozen_summary if product_has_frozen_category(product) else ready_summary
            bucket[product.name] = bucket.get(product.name, 0) + float(item.quantity)

        frozen_list = sorted(frozen_summary.items())
        ready_list = sorted(ready_summary.items())

        max_len = max(len(frozen_list), len(ready_list))
        frozen_list += [("", "")] * (max_len - len(frozen_list))
        ready_list += [("", "")] * (max_len - len(ready_list))

        delivery_dates = queryset.values_list("delivery_date", flat=True).distinct()
        return frozen_list, ready_list, delivery_dates

    def _food_summary_filename_suffix(self, delivery_dates) -> str:
        labels = sorted(
            {d.strftime("%d-%b-%Y") for d in delivery_dates if d is not None}
        )
        return ", ".join(labels) if labels else "Orders"

    def food_summary_csv(self, request, queryset):
        """
        Export a food summary of all products and their total quantities for selected orders as CSV.
        Frozen products are on the left, fresh products on the right.
        """
        frozen_list, ready_list, delivery_dates = self._build_food_summary_rows(
            queryset
        )
        filename_suffix = self._food_summary_filename_suffix(delivery_dates)

        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="{filename_suffix}_Products.csv"'
        )
        writer = csv.writer(response)
        writer.writerow(["Frozen Product", "Quantity", "", "Ready Product", "Quantity"])
        for (f_name, f_qty), (r_name, r_qty) in zip(frozen_list, ready_list):
            writer.writerow([f_name, f_qty, "", r_name, r_qty])
        return response

    food_summary_csv.short_description = "Export Food Summary as CSV"

    def food_summary_excel(self, request, queryset):
        """
        Export a food summary of all products and their total quantities for selected orders as Excel.
        Frozen products are on the left, fresh products on the right.
        """
        frozen_list, ready_list, delivery_dates = self._build_food_summary_rows(
            queryset
        )

        filename = (
            self._food_summary_filename_suffix(delivery_dates) + "_Products.xlsx"
        )

        # Create Excel workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Food Summary"

        ws.append(["Frozen Product", "Quantity", "", "Ready Product", "Quantity"])

        for (f_name, f_qty), (r_name, r_qty) in zip(frozen_list, ready_list):
            ws.append([f_name, f_qty, "", r_name, r_qty])

        # Auto-size columns
        for col in ws.columns:
            max_length = max(len(str(cell.value or "")) for cell in col)
            col_letter = get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = max_length + 3

        # Return HTTP response
        response = HttpResponse(
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        wb.save(response)
        return response

    food_summary_excel.short_description = "Export Food Summary as Excel"

    def export_vat_summary_file(self, request, queryset):
        """
        Export selected orders to Excel with: order date, client full name,
        sum ex VAT, VAT sum, total sum.
        """
        VAT_RATE = Decimal("0.20")

        def order_summary(order):
            items_net = Decimal("0")
            items_vat = Decimal("0")
            for item in order.items.select_related("product").all():
                line_gross = Decimal(str(item.get_total_price() or 0))
                vat_rate = VAT_RATE if (item.product and getattr(item.product, "vat", False)) else Decimal("0")
                if vat_rate > 0:
                    line_net = (line_gross / (Decimal("1") + vat_rate)).quantize(Decimal("0.01"))
                else:
                    line_net = line_gross
                line_vat = (line_gross - line_net).quantize(Decimal("0.01"))
                items_net += line_net
                items_vat += line_vat
            # Promo discount sits outside the VAT base, exactly like `discount`,
            # so sum_ex_vat + vat_sum keeps matching order.total_price.
            sum_ex_vat = (items_net + order.delivery_fee + order.holiday_fee_amount - order.discount - order.promo_discount).quantize(Decimal("0.01"))
            return {
                "order_date": order.delivery_date.strftime("%Y-%m-%d") if order.delivery_date else "",
                "client_full_name": order.customer.name if order.customer else "",
                "sum_ex_vat": float(sum_ex_vat),
                "vat_sum": float(items_vat),
                "total_sum": float(order.total_price),
            }

        queryset = queryset.prefetch_related("items__product").order_by("delivery_date", "id")
        rows = [order_summary(order) for order in queryset]

        wb = Workbook()
        ws = wb.active
        ws.title = "Orders Summary"
        ws.append(["Order date", "Client full name", "Sum ex VAT", "VAT sum", "Total sum"])
        for r in rows:
            ws.append([r["order_date"], r["client_full_name"], r["sum_ex_vat"], r["vat_sum"], r["total_sum"]])

        for col in ws.columns:
            max_length = max(len(str(cell.value or "")) for cell in col)
            col_letter = get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = min(max_length + 2, 50)

        delivery_dates = queryset.values_list("delivery_date", flat=True).distinct()
        filename = (
            ", ".join(sorted({d.strftime("%d-%b-%Y") for d in delivery_dates if d}))
            or "orders"
        ) + "_summary.xlsx"

        response = HttpResponse(
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        wb.save(response)
        return response

    export_vat_summary_file.short_description = "Export VAT Summary"
