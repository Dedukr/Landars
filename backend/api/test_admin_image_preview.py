from django.contrib import admin
from django.conf import settings
from django.test import TestCase, override_settings

from api.admin import ProductImageInline
from api.models import Product, ProductImage


# The collected-static manifest is built at image build time and does not list files
# added since; plain storage keeps these tests independent of it.
PLAIN_STATIC = {
    **settings.STORAGES,
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(STORAGES=PLAIN_STATIC)
class ProductImageInlinePreviewTests(TestCase):
    """The admin preview is the same square, centre-cropped frame the shop uses."""

    def setUp(self):
        self.inline = ProductImageInline(Product, admin.site)
        self.product = Product.objects.create(name="Preview cake", base_price=5)

    def render(self, obj):
        return str(self.inline.image_preview(obj))

    def test_saved_photo_is_shown_in_the_square_box(self):
        photo = ProductImage.objects.create(
            product=self.product, image_url="https://cdn.test/cake.jpg", sort_order=0
        )
        html = self.render(photo)
        self.assertIn("product-photo-preview", html)
        self.assertIn('src="https://cdn.test/cake.jpg"', html)
        self.assertIn("is-primary", html)
        self.assertNotIn("is-empty", html)

    def test_only_the_first_photo_is_marked_main(self):
        ProductImage.objects.create(product=self.product, image_url="https://cdn.test/a.jpg", sort_order=0)
        second = ProductImage.objects.create(
            product=self.product, image_url="https://cdn.test/b.jpg", sort_order=1
        )
        self.assertNotIn("is-primary", self.render(second))

    def test_new_row_has_empty_placeholder_and_no_src(self):
        html = self.render(ProductImage())
        self.assertIn("is-empty", html)
        self.assertNotIn("src=", html)

    def test_media_loads_the_live_preview_script_and_square_css(self):
        media = str(self.inline.media)
        self.assertIn("admin/js/product_image_preview.js", media)
        self.assertIn("admin/css/product_image_inline.css", media)

    def test_product_page_renders_with_the_preview(self):
        from django.contrib.auth import get_user_model

        admin_user = get_user_model().objects.create_superuser(
            name="Preview Admin", email="preview-admin@example.com", password="pass"
        )
        self.client.force_login(admin_user)
        ProductImage.objects.create(product=self.product, image_url="https://cdn.test/cake.jpg")
        response = self.client.get(f"/admin/api/product/{self.product.pk}/change/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "product-photo-preview")
        self.assertContains(response, "product_image_preview.js")
