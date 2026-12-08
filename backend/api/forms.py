"""
Custom forms for product image management in admin.
"""

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import Max
from django.forms.models import BaseInlineFormSet
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

from .models import (
    CategoryGroup,
    Order,
    OrderItem,
    Product,
    ProductCategory,
    ProductFamily,
    ProductImage,
    ReviewImage,
)
from .r2_storage import (
    delete_image_from_r2,
    object_key_from_public_url,
    upload_compressed_image_to_r2,
    validate_image_size,
    validate_image_type,
)


class ProductImageAdminForm(forms.ModelForm):
    """
    Custom form for ProductImage admin that allows file upload directly.
    If image_file is provided, it uploads to R2 and saves the URL.
    """

    image_file = forms.ImageField(
        required=False,
        label="Upload Image",
        help_text=f"Upload an image file (max {settings.MAX_IMAGE_SIZE / (1024*1024):.0f}MB). Supported formats: JPEG, PNG, WebP",
    )

    class Meta:
        model = ProductImage
        fields = "__all__"
        widgets = {
            "image_url": forms.URLInput(
                attrs={
                    "placeholder": "Or paste image URL here",
                    "style": "width: 100%;",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Make image_url not required since we can upload a file instead
        self.fields["image_url"].required = False

        # Add custom styling to image_file field
        self.fields["image_file"].widget.attrs.update(
            {
                "accept": "image/jpeg,image/png,image/webp",
                "style": "margin-bottom: 10px;",
            }
        )

    def clean(self):
        cleaned_data = super().clean()
        image_file = cleaned_data.get("image_file")
        image_url = cleaned_data.get("image_url")

        # Must have either a file or a URL
        if not image_file and not image_url:
            raise ValidationError(
                "Please either upload an image file or provide an image URL."
            )

        # If file is provided, validate it
        if image_file:
            # Validate file size
            if not validate_image_size(image_file.size):
                max_size_mb = settings.MAX_IMAGE_SIZE / (1024 * 1024)
                raise ValidationError(
                    f"Image file size exceeds maximum allowed size of {max_size_mb}MB"
                )

            # Validate file type
            content_type = image_file.content_type
            if not validate_image_type(content_type):
                raise ValidationError(
                    f"Invalid image type. Allowed types: {', '.join(settings.ALLOWED_IMAGE_TYPES)}"
                )

        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        image_file = self.cleaned_data.get("image_file")

        # If a file was uploaded, compress and upload it to R2
        if image_file:
            try:
                # Get product ID (required for compression upload)
                product_id = instance.product.id if instance.product else None
                if not product_id:
                    raise ValidationError(
                        "Product must be set before uploading images."
                    )

                # Reset file pointer and read content
                image_file.seek(0)
                file_content = image_file.read()

                # Compress and upload to R2
                upload_result = upload_compressed_image_to_r2(
                    file_content,
                    image_file.name,
                    product_id=product_id,
                    max_width=1920,
                    max_height=1920,
                    quality=85,
                )

                # Set the public URL from compressed upload
                instance.image_url = upload_result["public_url"]

            except Exception as e:
                import traceback

                error_details = traceback.format_exc()
                print(f"R2 Upload Error: {error_details}")
                raise ValidationError(f"Failed to upload image to R2: {str(e)}")

        if commit:
            instance.save()

        return instance


class ProductImageInlineForm(forms.ModelForm):
    """
    Custom inline form for product images.
    Simplified version for inline editing.
    """

    image_file = forms.ImageField(
        required=False, label="Upload", help_text="Upload image"
    )

    class Meta:
        model = ProductImage
        fields = ["image_url", "sort_order", "alt_text"]
        widgets = {
            "image_url": forms.URLInput(
                attrs={"placeholder": "Or paste URL", "style": "width: 100%;"}
            ),
        }
        help_texts = {
            "sort_order": "First image (0) is automatically primary",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["image_url"].required = False
        self.fields["image_file"].widget.attrs.update(
            {"accept": "image/jpeg,image/png,image/webp", "class": "image-upload-field"}
        )

    def clean(self):
        cleaned_data = super().clean()
        image_file = cleaned_data.get("image_file")
        image_url = cleaned_data.get("image_url")

        # Skip validation for DELETE checkbox
        if self.cleaned_data.get("DELETE"):
            return cleaned_data

        # Must have either a file or a URL (but not for new empty forms)
        if not image_file and not image_url and self.instance.pk is None:
            # This is a new empty inline form, skip validation
            return cleaned_data

        if not image_file and not image_url and self.instance.pk:
            # Existing instance must have a URL
            raise ValidationError(
                "Please either upload an image file or provide an image URL."
            )

        # If file is provided, validate it
        if image_file:
            if not validate_image_size(image_file.size):
                max_size_mb = settings.MAX_IMAGE_SIZE / (1024 * 1024)
                raise ValidationError(
                    f"Image file size exceeds maximum allowed size of {max_size_mb}MB"
                )

            content_type = image_file.content_type
            if not validate_image_type(content_type):
                raise ValidationError(
                    f"Invalid image type. Allowed types: {', '.join(settings.ALLOWED_IMAGE_TYPES)}"
                )

        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        image_file = self.cleaned_data.get("image_file")

        if image_file:
            try:
                # Get product ID (required for compression upload)
                product_id = instance.product.id if instance.product else None
                if not product_id:
                    raise ValidationError(
                        "Product must be set before uploading images."
                    )

                # Reset file pointer and read content
                image_file.seek(0)
                file_content = image_file.read()

                # Compress and upload to R2
                upload_result = upload_compressed_image_to_r2(
                    file_content,
                    image_file.name,
                    product_id=product_id,
                    max_width=1920,
                    max_height=1920,
                    quality=85,
                )

                # Set the public URL from compressed upload
                instance.image_url = upload_result["public_url"]

            except Exception as e:
                import traceback

                error_details = traceback.format_exc()
                print(f"R2 Upload Error: {error_details}")
                raise ValidationError(f"Failed to upload image to R2: {str(e)}")

        if commit:
            instance.save()

        return instance


class ReviewImageInlineForm(forms.ModelForm):
    """Inline form for review photos — uploads to Cloudflare R2 under reviews/{id}/."""

    image_file = forms.ImageField(
        required=False, label="Upload", help_text="Upload image"
    )

    class Meta:
        model = ReviewImage
        fields = ["image_url", "sort_order", "alt_text"]
        widgets = {
            "image_url": forms.URLInput(
                attrs={"placeholder": "Or paste URL", "style": "width: 100%;"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["image_url"].required = False
        self.fields["image_file"].widget.attrs.update(
            {"accept": "image/jpeg,image/png,image/webp", "class": "image-upload-field"}
        )

    def clean(self):
        cleaned_data = super().clean()
        image_file = cleaned_data.get("image_file")
        image_url = cleaned_data.get("image_url")

        if self.cleaned_data.get("DELETE"):
            return cleaned_data

        if not image_file and not image_url and self.instance.pk is None:
            return cleaned_data

        if not image_file and not image_url and self.instance.pk:
            raise ValidationError(
                "Please either upload an image file or provide an image URL."
            )

        if image_file:
            if not validate_image_size(image_file.size):
                max_size_mb = settings.MAX_IMAGE_SIZE / (1024 * 1024)
                raise ValidationError(
                    f"Image file size exceeds maximum allowed size of {max_size_mb}MB"
                )
            content_type = image_file.content_type
            if not validate_image_type(content_type):
                raise ValidationError(
                    f"Invalid image type. Allowed types: {', '.join(settings.ALLOWED_IMAGE_TYPES)}"
                )

        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        image_file = self.cleaned_data.get("image_file")

        if image_file:
            try:
                review_id = instance.review_id or (
                    instance.review.id if instance.review else None
                )
                folder = f"reviews/{review_id}" if review_id else "reviews/temp"

                image_file.seek(0)
                file_content = image_file.read()

                upload_result = upload_compressed_image_to_r2(
                    file_content,
                    image_file.name,
                    folder=folder,
                    max_width=1920,
                    max_height=1920,
                    quality=85,
                )
                instance.image_url = upload_result["public_url"]
            except Exception as e:
                import traceback

                print(f"R2 Upload Error: {traceback.format_exc()}")
                raise ValidationError(f"Failed to upload image to R2: {str(e)}")

        if commit:
            instance.save()

        return instance


class QuantityLabelWidget(forms.Widget):
    """
    Custom widget that displays quantity as a text label (for deleted products).
    """
    
    def __init__(self, quantity=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.quantity = quantity
    
    def render(self, name, value, attrs=None, renderer=None):
        # Display quantity as text label with transparent background
        quantity_display = str(self.quantity) if self.quantity is not None else "0"
        return format_html(
            '<div style="padding: 5px 0; background-color: transparent; color: var(--body-fg, #333);">{}</div>'
            '<input type="hidden" name="{}" value="{}">',
            quantity_display,
            name,
            quantity_display
        )


class DeletedProductWidget(forms.TextInput):
    """
    Custom widget that displays stored product info when product is deleted.
    """
    
    def __init__(self, item_name=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.item_name = item_name
        self.attrs.update({
            "readonly": True,
            "disabled": True,  # Disable to prevent form submission (value stays None)
            "style": "background-color: transparent; border: none; padding: 0; width: 100%;",
            "class": "readonly-product-field"
        })
    
    def format_value(self, value):
        """Return the stored item name with indicator."""
        if self.item_name:
            return self.item_name  # Return just the name, we'll add styling in render
        return "Product deleted (no stored info)"
    
    def render(self, name, value, attrs=None, renderer=None):
        # Use the formatted value for display only
        formatted_value = self.format_value(value)
        
        # If we have an item name, format it with HTML to make "(no longer available)" red
        if self.item_name:
            html_content = format_html(
                '<span style="color: var(--body-fg, inherit);">{}</span> '
                '<span style="color: #d32f2f;">(no longer available)</span>',
                self.item_name
            )
            # Create a div that displays the HTML content with transparent background
            # Using CSS variables for theme compatibility (falls back to inherit for light theme)
            return format_html(
                '<div style="padding: 5px 0; background-color: transparent; color: var(--body-fg, #333);">{}</div>'
                '<input type="hidden" name="{}" value="">',
                html_content,
                name
            )
        else:
            # Fallback for items without stored info
            return format_html(
                '<div style="padding: 5px 0; background-color: transparent; color: var(--body-quiet-color, #999); font-style: italic;">{}</div>'
                '<input type="hidden" name="{}" value="">',
                formatted_value,
                name
            )


class ItemNameDisplayWidget(forms.Widget):
    """
    Custom widget that displays item_name as text but preserves product_id in hidden input.
    Prevents column misalignment in admin inline tables.
    """
    
    def __init__(self, item_name=None, product_id=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.item_name = item_name
        self.product_id = product_id
    
    def render(self, name, value, attrs=None, renderer=None):
        # Display item_name as text, preserve product_id in hidden input
        display_text = self.item_name or "-"
        product_id_value = str(self.product_id) if self.product_id else ""
        
        return format_html(
            '<div style="padding: 5px 0; background-color: transparent; color: var(--body-fg, #333);">{}</div>'
            '<input type="hidden" name="{}" value="{}">',
            display_text,
            name,
            product_id_value
        )


class OrderItemInlineForm(forms.ModelForm):
    """
    Custom form for OrderItem inline.
    Automatically syncs item_name and item_price snapshots when product changes.
    For existing items, displays item_name instead of product field.
    """
    
    class Meta:
        model = OrderItem
        fields = ["product", "quantity"]
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        instance = kwargs.get("instance")
        
        # For existing items, replace product widget with item_name display
        if instance and instance.pk:
            # Use custom widget that displays item_name but preserves product_id
            item_name = instance.item_name or (instance.product.name if instance.product else "Deleted product")
            product_id = instance.product_id if instance.product else None
            self.fields["product"].widget = ItemNameDisplayWidget(
                item_name=item_name,
                product_id=product_id
            )
            self.fields["product"].required = False
        
        # Handle deleted products
        if instance and instance.pk and not instance.product and instance.item_name:
            self._deleted_product = True
        else:
            self._deleted_product = False
    
    def clean_product(self):
        """
        Ensure that deleted products remain None.
        """
        product = self.cleaned_data.get("product")
        
        # If this was a deleted product, keep it as None
        if self._deleted_product:
            return None
        
        return product
    
    def save(self, commit=True):
        """
        Update snapshots only when:
        1. A new order item is added (product is set)
        2. An existing order item's product is changed in the form
        
        Snapshots are NOT updated when just saving the order without changing products.
        """
        instance = super().save(commit=False)
        
        if instance.product:
            if not instance.pk:
                # New order item - populate snapshots from product
                instance.item_name = instance.product.display_name
                instance.item_price = instance.product.price
            else:
                # Existing order item - check if product was changed
                try:
                    original = OrderItem.objects.get(pk=instance.pk)
                    original_product_id = original.product_id if original.product else None
                    new_product_id = instance.product_id if instance.product else None
                    
                    # Only update snapshots if product_id actually changed in the form
                    if original_product_id != new_product_id:
                        instance.item_name = instance.product.display_name
                        instance.item_price = instance.product.price
                except OrderItem.DoesNotExist:
                    # Shouldn't happen, but handle gracefully
                    instance.item_name = instance.product.display_name
                    instance.item_price = instance.product.price
        
        if commit:
            instance.save()
        return instance
    


class OrderItemInlineFormSet(BaseInlineFormSet):
    """
    Custom formset for OrderItem that validates for duplicate products.
    """

    def clean(self):
        """
        Validate that no duplicate products exist in the formset.
        """
        if any(self.errors):
            # Don't validate if there are already form errors
            return

        products_seen = {}
        existing_order_items = {}

        # Get the order instance
        if self.instance and self.instance.pk:
            order = self.instance
            # Get existing items in the database for this order
            # Exclude items that are being edited in this formset
            existing_items = OrderItem.objects.filter(order=order).exclude(
                pk__in=[form.instance.pk for form in self.forms if form.instance and form.instance.pk]
            )
            for item in existing_items:
                if item.product:
                    existing_order_items[item.product.id] = item

        for form in self.forms:
            # Skip forms that have errors
            if form.errors:
                continue
            
            # Skip if form doesn't have cleaned_data (not yet cleaned or empty)
            if not hasattr(form, 'cleaned_data') or not form.cleaned_data:
                continue

            # Skip deleted forms
            if form.cleaned_data.get("DELETE", False):
                continue

            product = form.cleaned_data.get("product")
            if not product:
                continue

            product_id = product.id

            # Check if product already exists in database (not in this formset)
            if product_id in existing_order_items:
                form.add_error(
                    "product",
                    ValidationError("This product already exists in this order.")
                )
                continue

            # Check for duplicates within the formset
            if product_id in products_seen:
                # This product was already seen in another form
                form.add_error(
                    "product",
                    ValidationError("This product already exists in this order.")
                )
            else:
                products_seen[product_id] = product


class SingleImageModelForm(forms.ModelForm):
    """
    Shared admin form for models with a single optional ``image_url``.

    Upload one image file (compressed to R2) or paste a URL. Uploading a new file
    replaces the previous image and deletes the old R2 object when it is ours.
    Check ``clear_image`` or clear the URL field to remove the image (and delete
    our R2 object). The storefront then falls back to the top-seller product image.
    """

    image_file = forms.ImageField(
        required=False,
        label="Upload image",
        help_text=(
            f"Upload one image (max {settings.MAX_IMAGE_SIZE / (1024 * 1024):.0f}MB). "
            "JPEG, PNG, or WebP. Replaces the current image if one exists."
        ),
    )
    clear_image = forms.BooleanField(
        required=False,
        label="Remove image",
        help_text=(
            "Check to remove the current image (deletes it from cloud storage). "
            "The website will fall back to the top-seller product image."
        ),
    )

    r2_folder_prefix = "misc"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "image_url" in self.fields:
            self.fields["image_url"].required = False
            self.fields["image_url"].help_text = (
                "Filled automatically on upload, or paste an external URL."
            )
            self.fields["image_url"].widget = forms.URLInput(
                attrs={
                    "placeholder": "Or paste image URL",
                    "style": "width: 100%;",
                }
            )
        self.fields["image_file"].widget.attrs.update(
            {
                "accept": "image/jpeg,image/png,image/webp",
                "style": "margin-bottom: 10px;",
            }
        )

    def clean(self):
        cleaned_data = super().clean()
        image_file = cleaned_data.get("image_file")
        if not image_file:
            return cleaned_data

        if not validate_image_size(image_file.size):
            max_size_mb = settings.MAX_IMAGE_SIZE / (1024 * 1024)
            raise ValidationError(
                f"Image file size exceeds maximum allowed size of {max_size_mb}MB"
            )

        content_type = image_file.content_type
        if not validate_image_type(content_type):
            raise ValidationError(
                f"Invalid image type. Allowed types: {', '.join(settings.ALLOWED_IMAGE_TYPES)}"
            )
        return cleaned_data

    def _r2_folder(self, instance) -> str:
        if instance.pk:
            return f"{self.r2_folder_prefix}/{instance.pk}"
        return f"{self.r2_folder_prefix}/temp"

    @staticmethod
    def _delete_r2_if_ours(image_url: str | None) -> None:
        old_key = object_key_from_public_url(image_url)
        if old_key:
            delete_image_from_r2(old_key)

    def save(self, commit=True):
        instance = super().save(commit=False)
        image_file = self.cleaned_data.get("image_file")
        clear_image = self.cleaned_data.get("clear_image")
        previous_url = None
        if self.instance.pk:
            previous_url = (
                type(instance)
                .objects.filter(pk=self.instance.pk)
                .values_list("image_url", flat=True)
                .first()
            )

        new_url = (instance.image_url or "").strip() or None
        instance.image_url = new_url

        if image_file:
            # Need a PK for a stable R2 folder — save first if new.
            if not instance.pk:
                instance.save()

            try:
                image_file.seek(0)
                file_content = image_file.read()
                upload_result = upload_compressed_image_to_r2(
                    file_content,
                    image_file.name,
                    folder=self._r2_folder(instance),
                    max_width=1920,
                    max_height=1920,
                    quality=85,
                )
                instance.image_url = upload_result["public_url"]
            except Exception as e:
                import traceback

                print(f"R2 Upload Error: {traceback.format_exc()}")
                raise ValidationError(f"Failed to upload image to R2: {str(e)}")

            if previous_url and previous_url != instance.image_url:
                self._delete_r2_if_ours(previous_url)

        elif clear_image or not new_url:
            # Checkbox or emptied URL field — drop DB value and delete our R2 object.
            if previous_url:
                self._delete_r2_if_ours(previous_url)
            instance.image_url = None

        elif previous_url and previous_url != new_url:
            # Replaced with a different URL (e.g. pasted external) — delete old R2 object.
            self._delete_r2_if_ours(previous_url)

        if commit:
            instance.save()
            self.save_m2m()

        return instance


class ProductCategoryAdminForm(SingleImageModelForm):
    r2_folder_prefix = "categories"

    class Meta:
        model = ProductCategory
        fields = ["name", "description", "image_url"]


class CategoryGroupAdminForm(SingleImageModelForm):
    r2_folder_prefix = "category-groups"

    class Meta:
        model = CategoryGroup
        fields = [
            "name",
            "description",
            "storage_filter",
            "ships_by_post",
            "image_url",
            "categories",
        ]

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("storage_filter") and cleaned.get("ships_by_post"):
            raise ValidationError(
                "A shortcut tile is either a storage tile (Frozen / Fresh) "
                "or a 'sent by post' tile, not both."
            )
        return cleaned


# --- Product family ("card") editor ---------------------------------------------------
#
# One page for a whole card: the card itself plus one block per version (filling × size
# × storage) with its price, text and photos, instead of a card page and a separate
# product page per version.


class MultipleFileInput(forms.FileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    """Several image files from one ``<input multiple>``; cleans to a list (maybe empty)."""

    widget = MultipleFileInput

    def clean(self, data, initial=None):
        clean_one = super().clean
        files = data if isinstance(data, (list, tuple)) else [data]
        return [clean_one(f, initial) for f in files if f]

    def has_changed(self, initial, data):
        return bool(data)


class PhotoStripWidget(forms.CheckboxSelectMultiple):
    """
    The photos a version already has, as square thumbnails (the shop's frame, centre
    crop) each with a "Remove" tick. Choices are ``(photo id, photo url)``.
    """

    def render(self, name, value, attrs=None, renderer=None):
        ticked = {str(v) for v in (value or [])}
        base_id = (attrs or {}).get("id") or f"id_{name}"
        if not self.choices:
            return format_html('<p class="family-photos-none">No photos yet.</p>')
        return format_html(
            '<div class="family-photo-strip">{}</div>',
            format_html_join(
                "",
                '<label class="family-photo{}" for="{}">'
                '<span class="family-photo__frame"><img src="{}" alt="" loading="lazy">'
                '<span class="family-photo__main">Main</span></span>'
                '<span class="family-photo__remove">'
                '<input type="checkbox" name="{}" value="{}" id="{}"{}> Remove'
                "</span></label>",
                (
                    (
                        " is-main" if index == 0 else "",
                        f"{base_id}_{index}",
                        url,
                        name,
                        photo_id,
                        f"{base_id}_{index}",
                        mark_safe(" checked") if str(photo_id) in ticked else "",
                    )
                    for index, (photo_id, url) in enumerate(self.choices)
                ),
            ),
        )


class FamilyProductForm(forms.ModelForm):
    """One version on a card: its own price, weight, VAT, text and photos."""

    new_photos = MultipleImageField(
        required=False,
        label="Add photos",
        help_text=(
            "Pick one or several files. A version's first photo is its main photo; "
            "to reorder photos open the version with its Change link."
        ),
    )
    remove_photos = forms.MultipleChoiceField(
        required=False, label="Photos", widget=PhotoStripWidget
    )

    class Meta:
        model = Product
        fields = [
            "filling",
            "size",
            "storage",
            "name",
            "base_price",
            "weight",
            "vat",
            "ships_by_post",
            "active",
            "available_for",
            "description",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3, "style": "width: 95%;"}),
        }

    # A new version that only carries copied defaults is not a real version yet.
    TYPED_KEYS = ("name", "filling", "size", "description")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["name"].required = False
        self.fields["name"].help_text = (
            "Leave empty to use the filling and the card title, e.g. 'Beef Pelmeni'."
        )
        self.fields["description"].required = False
        self.fields["description"].help_text = (
            "Leave empty to show the card's text."
        )
        # Left out of a post, the version keeps its order types (new ones: regular orders only).
        self.fields["available_for"].required = False
        self.fields["new_photos"].widget.attrs.update(
            {"accept": "image/jpeg,image/png,image/webp", "class": "family-photo-input"}
        )
        photos = list(self.instance.images.all()) if self.instance.pk else []
        self.fields["remove_photos"].choices = [(str(p.pk), p.image_url) for p in photos]

    def has_changed(self):
        if self.instance.pk:
            return super().has_changed()
        if not self.is_bound:
            return False
        typed = any(
            (self.data.get(self.add_prefix(key)) or "").strip() for key in self.TYPED_KEYS
        )
        # An empty upload set reaches the form as a plain dict, not a MultiValueDict.
        files = self.files
        picked = files.getlist(self.add_prefix("new_photos")) if hasattr(files, "getlist") else []
        return typed or bool(picked)

    def clean_new_photos(self):
        files = self.cleaned_data.get("new_photos") or []
        for image_file in files:
            if not validate_image_size(image_file.size):
                max_size_mb = settings.MAX_IMAGE_SIZE / (1024 * 1024)
                raise ValidationError(
                    f"{image_file.name}: larger than the {max_size_mb:.0f}MB limit."
                )
            if not validate_image_type(image_file.content_type):
                raise ValidationError(
                    f"{image_file.name}: use JPEG, PNG or WebP."
                )
        return files

    def apply_photos(self) -> list[str]:
        """
        Remove the ticked photos and add the new ones. Runs after the product is saved
        (a new version needs its id for the storage folder). Returns problems to show.
        """
        problems: list[str] = []
        product = self.instance

        for photo in ProductImage.objects.filter(
            product=product, pk__in=self.cleaned_data.get("remove_photos") or []
        ):
            shared = (
                ProductImage.objects.filter(image_url=photo.image_url)
                .exclude(pk=photo.pk)
                .exists()
            )
            if shared:
                # Another version uses the same file: drop only this link.
                ProductImage.objects.filter(pk=photo.pk).delete()
            else:
                photo.delete()

        new_files = self.cleaned_data.get("new_photos") or []
        if new_files:
            last = product.images.aggregate(top=Max("sort_order"))["top"]
            order = 0 if last is None else last + 1
            for image_file in new_files:
                try:
                    image_file.seek(0)
                    result = upload_compressed_image_to_r2(
                        image_file.read(),
                        image_file.name,
                        product_id=product.pk,
                        max_width=1920,
                        max_height=1920,
                        quality=85,
                    )
                except Exception as exc:  # noqa: BLE001 - shown to the admin, not raised
                    problems.append(f"{image_file.name}: could not be uploaded ({exc}).")
                    continue
                ProductImage.objects.create(
                    product=product, image_url=result["public_url"], sort_order=order
                )
                order += 1
        return problems


class FamilyProductFormSet(BaseInlineFormSet):
    """Fills in a missing version name and rejects two versions that are the same."""

    def default_name(self, product) -> str:
        return " ".join(
            part for part in ((product.filling or "").strip(), self.instance.name) if part
        )

    def save_new(self, form, commit=True):
        if not form.instance.name:
            form.instance.name = self.default_name(form.instance)
        return super().save_new(form, commit=commit)

    def save_existing(self, form, obj, commit=True):
        if not form.instance.name:
            form.instance.name = self.default_name(form.instance)
        return super().save_existing(form, obj, commit=commit)

    def clean(self):
        super().clean()
        seen: set[tuple[str, str, str]] = set()
        for form in self.forms:
            if (
                not hasattr(form, "cleaned_data")
                or form.cleaned_data.get("DELETE")
                or not form.has_changed() and not form.instance.pk
            ):
                continue
            key = (
                (form.cleaned_data.get("filling") or "").strip().lower(),
                (form.cleaned_data.get("size") or "").strip().lower(),
                form.cleaned_data.get("storage") or "",
            )
            if key in seen:
                raise ValidationError(
                    "Two versions have the same filling, size and storage type. "
                    "Change one of them."
                )
            seen.add(key)


class ProductFamilyAdminForm(SingleImageModelForm):
    """Card settings, with an upload for the card's fallback photo."""

    r2_folder_prefix = "product-families"

    class Meta:
        model = ProductFamily
        fields = [
            "name",
            "description",
            "image_url",
            "filling_label",
            "size_label",
            "categories",
            "frozen_categories",
            "promo_group",
            "default_product",
        ]
