"""The card editor: a product family and all its versions (with photos) on one page."""

import io
from decimal import Decimal
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image

from api.models import Product, ProductCategory, ProductFamily, ProductImage

PLAIN_STATIC = {
    **settings.STORAGES,
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


def png(name="photo.png"):
    buffer = io.BytesIO()
    Image.new("RGB", (40, 60), (200, 120, 60)).save(buffer, "PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


def fake_upload(content, filename, product_id=None, **kwargs):
    return {"public_url": f"https://cdn.test/products/{product_id}/{filename}"}


def management(prefix, total, initial=0):
    return {
        f"{prefix}-TOTAL_FORMS": str(total),
        f"{prefix}-INITIAL_FORMS": str(initial),
        f"{prefix}-MIN_NUM_FORMS": "0",
        f"{prefix}-MAX_NUM_FORMS": "1000",
    }


def version(index, **values):
    base = {
        "id": "",
        "family": "",
        "filling": "",
        "size": "",
        "storage": "frozen",
        "name": "",
        "base_price": "11.00",
        "weight": "1.00",
        "active": "on",
        "description": "",
    }
    base.update(values)
    return {f"products-{index}-{key}": value for key, value in base.items()}


@override_settings(STORAGES=PLAIN_STATIC)
class FamilyCardEditorTests(TestCase):
    def setUp(self):
        admin_user = get_user_model().objects.create_superuser(
            name="Card Admin", email="card-admin@example.com", password="pass"
        )
        self.client.force_login(admin_user)
        self.shelf = ProductCategory.objects.create(name="Pelmeni & Varenyky")

    def family_post(self, versions, **card):
        data = {
            "name": "Pelmeni",
            "description": "Hand made.",
            "image_url": "",
            "filling_label": "Filling",
            "size_label": "Size",
            "categories": [str(self.shelf.pk)],
            "promo_group": "",
            "default_product": "",
            **management("products", len(versions), card.pop("initial", 0)),
            **card,
        }
        for index, values in enumerate(versions):
            data.update(version(index, **values))
        return data

    @patch("api.forms.upload_compressed_image_to_r2", side_effect=fake_upload)
    def test_card_and_versions_are_created_in_one_go(self, _upload):
        data = self.family_post(
            [
                {"filling": "Beef", "base_price": "12.00", "new_photos": [png("a.png"), png("b.png")]},
                {"filling": "Pork", "name": "Pork Pelmeni Deluxe", "ships_by_post": "on"},
            ]
        )
        response = self.client.post("/admin/api/productfamily/add/", data)
        self.assertEqual(response.status_code, 302, getattr(response, "context_data", None))

        family = ProductFamily.objects.get(name="Pelmeni")
        beef, pork = family.products.order_by("filling")
        # A version without a name takes "<filling> <card title>".
        self.assertEqual(beef.name, "Beef Pelmeni")
        self.assertEqual(pork.name, "Pork Pelmeni Deluxe")
        self.assertEqual((beef.base_price, beef.storage), (Decimal("12.00"), "frozen"))
        self.assertTrue(pork.ships_by_post)
        # Versions join the card's shelf without anyone choosing it again.
        self.assertEqual(list(beef.categories.all()), [self.shelf])
        self.assertEqual(list(pork.categories.all()), [self.shelf])
        # Photos land on the version, in the order picked; the first is the main photo.
        photos = list(beef.images.all())
        self.assertEqual([p.sort_order for p in photos], [0, 1])
        self.assertEqual(
            [p.image_url.rsplit("/", 1)[-1] for p in photos], ["a.png", "b.png"]
        )
        self.assertFalse(pork.images.exists())

    def test_untouched_extra_version_with_copied_defaults_is_ignored(self):
        data = self.family_post(
            [
                {"filling": "Beef"},
                {"filling": "", "name": "", "description": ""},  # only copied defaults
            ]
        )
        response = self.client.post("/admin/api/productfamily/add/", data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Product.objects.filter(family__name="Pelmeni").count(), 1)

    def test_two_identical_versions_are_reported_not_crashed(self):
        data = self.family_post([{"filling": "Beef"}, {"filling": "beef"}])
        response = self.client.post("/admin/api/productfamily/add/", data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "same filling, size and storage")
        self.assertFalse(ProductFamily.objects.filter(name="Pelmeni").exists())

    @patch("api.forms.upload_compressed_image_to_r2", side_effect=RuntimeError("R2 is down"))
    def test_failed_upload_keeps_the_version_and_says_so(self, _upload):
        data = self.family_post([{"filling": "Beef", "new_photos": [png("a.png")]}])
        response = self.client.post("/admin/api/productfamily/add/", data, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Product.objects.filter(name="Beef Pelmeni").exists())
        self.assertFalse(ProductImage.objects.exists())
        self.assertContains(response, "could not be uploaded")

    def edit_data(self, family, product, **changes):
        data = self.family_post(
            [
                {
                    "id": str(product.pk),
                    "family": str(family.pk),
                    "filling": product.filling,
                    "name": product.name,
                    "storage": product.storage,
                    "base_price": str(product.base_price),
                    "weight": str(product.weight),
                    **changes,
                }
            ],
            initial=1,
        )
        return data

    def make_card(self):
        family = ProductFamily.objects.create(name="Pelmeni")
        family.categories.add(self.shelf)
        beef = Product.objects.create(
            name="Beef Pelmeni", family=family, filling="Beef", storage="frozen", base_price=12
        )
        return family, beef

    @patch("api.r2_storage.delete_image_from_r2")
    @patch("api.r2_storage.object_key_from_public_url", return_value="key")
    def test_removing_a_photo_deletes_it_from_storage_unless_another_version_uses_it(
        self, _key, delete_r2
    ):
        family, beef = self.make_card()
        own = ProductImage.objects.create(product=beef, image_url="https://cdn.test/own.jpg", sort_order=0)
        shared = ProductImage.objects.create(product=beef, image_url="https://cdn.test/shared.jpg", sort_order=1)
        other = Product.objects.create(name="Other", base_price=1)
        ProductImage.objects.create(product=other, image_url="https://cdn.test/shared.jpg")

        data = self.edit_data(family, beef, remove_photos=[str(own.pk), str(shared.pk)])
        response = self.client.post(f"/admin/api/productfamily/{family.pk}/change/", data)
        self.assertEqual(response.status_code, 302, getattr(response, "context_data", None))

        self.assertFalse(beef.images.exists())
        # The file only the removed photo used is deleted; the shared one stays for the other version.
        delete_r2.assert_called_once_with("key")
        self.assertTrue(other.images.filter(image_url="https://cdn.test/shared.jpg").exists())

    @patch("api.forms.upload_compressed_image_to_r2", side_effect=fake_upload)
    def test_new_photos_are_added_after_the_existing_ones(self, _upload):
        family, beef = self.make_card()
        ProductImage.objects.create(product=beef, image_url="https://cdn.test/first.jpg", sort_order=0)
        data = self.edit_data(family, beef, new_photos=[png("second.png")])
        self.client.post(f"/admin/api/productfamily/{family.pk}/change/", data)
        self.assertEqual(
            [(p.sort_order, p.image_url.rsplit("/", 1)[-1]) for p in beef.images.all()],
            [(0, "first.jpg"), (1, "second.png")],
        )

    def test_pages_render_with_the_editor(self):
        add = self.client.get("/admin/api/productfamily/add/")
        self.assertContains(add, "products-0-filling")  # first version is ready to fill in
        self.assertContains(add, "family_card_editor.js")

        family, beef = self.make_card()
        ProductImage.objects.create(product=beef, image_url="https://cdn.test/first.jpg", sort_order=0)
        change = self.client.get(f"/admin/api/productfamily/{family.pk}/change/")
        self.assertEqual(change.status_code, 200)
        self.assertContains(change, "family-photo-strip")
        self.assertContains(change, "https://cdn.test/first.jpg")
        self.assertContains(change, "products-0-base_price")
