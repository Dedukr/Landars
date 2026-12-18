from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from account import tasks as account_tasks
from account.models import PasswordResetToken
from api.models import Order, OrderItem, Product
from localization.content import storage_suffix
from localization.models import TranslationRecord

User = get_user_model()
LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "l10n-orders"}}
PLAIN_STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


def make_user(email="ana@example.com", **extra):
    return User.objects.create_user(
        email=email, password="Sup3rSecret!", first_name="Ana", surname="Lee", **extra
    )


@override_settings(CACHES=LOCMEM, TRANSLATION_ENABLED=False)
class OrderLineNameTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.order = Order.objects.create(customer=self.user)
        self.frozen = Product.objects.create(
            name="Beef pelmeni",
            name_ru="Пельмени с говядиной",
            name_uk="Пельмені з яловичиною",
            base_price=Decimal("9.00"),
            storage=Product.Storage.FROZEN,
        )
        self.plain = Product.objects.create(name="Honey cake", base_price=Decimal("5.00"))

    def test_a_new_line_freezes_its_name_in_every_language(self):
        line = OrderItem.objects.create(order=self.order, product=self.frozen, quantity=1)
        self.assertEqual(line.item_name, "Beef pelmeni (Frozen)")
        self.assertTrue(line.item_name_ru.startswith("Пельмени с говядиной ("))
        self.assertTrue(line.item_name_uk.startswith("Пельмені з яловичиною ("))
        # Renaming the product later does not rewrite history.
        Product.objects.filter(pk=self.frozen.pk).update(name_ru="Другое")
        line.refresh_from_db()
        self.assertTrue(line.customer_item_name("ru").startswith("Пельмени с говядиной"))

    def test_untranslated_lines_pick_up_a_translation_that_arrives_later(self):
        line = OrderItem.objects.create(order=self.order, product=self.plain, quantity=1)
        self.assertEqual((line.item_name_ru, line.customer_item_name("ru")), ("", "Honey cake"))
        Product.objects.filter(pk=self.plain.pk).update(name_ru="Медовик")
        line.refresh_from_db()
        self.assertEqual(line.customer_item_name("ru"), "Медовик")
        self.assertEqual(line.customer_item_name("en"), "Honey cake")

    def test_the_order_api_shows_line_names_in_the_page_language(self):
        OrderItem.objects.create(order=self.order, product=self.frozen, quantity=2)
        client = APIClient()
        client.force_authenticate(self.user)
        data = client.get(f"/api/orders/{self.order.id}/", HTTP_X_SITE_LANGUAGE="uk").json()
        self.assertTrue(data["items"][0]["product_name"].startswith("Пельмені з яловичиною"))

    def test_backfill_names_old_lines_with_the_storage_note_they_were_bought_with(self):
        line = OrderItem.objects.create(order=self.order, product=self.plain, quantity=1)
        OrderItem.objects.filter(pk=line.pk).update(item_name="Honey cake (Fresh)")
        Product.objects.filter(pk=self.plain.pk).update(name_ru="Медовик", name_uk="Медівник")
        out = StringIO()
        call_command("backfill_order_item_names", stdout=out)
        line.refresh_from_db()
        fresh = storage_suffix("ready", "ru")
        self.assertEqual(line.item_name_ru, f"Медовик ({fresh})")
        self.assertTrue(line.item_name_uk.startswith("Медівник ("))
        self.assertIn("Updated 1", out.getvalue())


@override_settings(
    CACHES=LOCMEM,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="noreply@example.com",
    FRONTEND_URL="https://shop.example",
    PASSWORD_RESET_RATE_LIMIT="1000/hour",
)
class CustomerEmailLanguageTests(TestCase):
    def test_a_reset_asked_from_the_ukrainian_site_is_written_for_it(self):
        user = make_user()
        with patch("account.views.send_password_reset_email_task.delay"):
            with self.captureOnCommitCallbacks(execute=True):
                APIClient().post(
                    "/api/auth/password-reset/",
                    {"email": user.email},
                    format="json",
                    HTTP_X_SITE_LANGUAGE="uk",
                )
        token = PasswordResetToken.objects.get(user=user)
        self.assertEqual(token.language, "uk")

        account_tasks.send_password_reset_email_task.run(token.pk)
        message = mail.outbox[-1]
        self.assertIn(f"https://shop.example/ua/reset-password?token={token.token}", message.body)
        self.assertIn('<html lang="uk">', message.alternatives[0][0])

    def test_without_a_page_language_the_account_language_is_used(self):
        user = make_user(email="bo@example.com")
        User.objects.filter(pk=user.pk).update(preferred_language="ru")
        token = PasswordResetToken.objects.create(user=user)
        self.assertEqual(token.language, "")
        account_tasks.send_password_reset_email_task.run(token.pk)
        self.assertIn("/ru/reset-password?token=", mail.outbox[-1].body)

    def test_english_customers_keep_the_english_email(self):
        user = make_user(email="cy@example.com")
        token = PasswordResetToken.objects.create(user=user)
        account_tasks.send_password_reset_email_task.run(token.pk)
        message = mail.outbox[-1]
        self.assertIn("/en/reset-password?token=", message.body)
        self.assertIn("Hello Ana Lee,", message.body)
        self.assertEqual(message.subject.split("]")[-1], "Password Reset Request")

    def test_an_account_opened_on_the_russian_site_gets_russian_emails(self):
        from localization.content import _explicit_language

        token = _explicit_language.set("ru")
        try:
            user = make_user(email="dee@example.com")
        finally:
            _explicit_language.reset(token)
        self.assertEqual(user.preferred_language, "ru")


@override_settings(CACHES=LOCMEM, TRANSLATION_ENABLED=False, STORAGES=PLAIN_STORAGES)
class TranslationAdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            email="admin@example.com", password="Sup3rSecret!", first_name="Ad", surname="Min"
        )
        self.client.force_login(self.admin)
        self.product = Product.objects.create(name="Beef pelmeni", base_price=Decimal("9.00"))

    def test_the_change_page_has_a_folded_translations_block(self):
        response = self.client.get(f"/admin/api/product/{self.product.pk}/change/")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("Translations", html)
        self.assertIn('name="name_ru"', html)
        self.assertIn('name="description_uk"', html)
        self.assertIn("Not translated yet", html)

    def test_a_translation_typed_in_the_admin_is_locked(self):
        from types import SimpleNamespace

        from django.contrib.admin.sites import site

        from api.admin import ProductAdmin

        model_admin = ProductAdmin(Product, site)
        self.product.name_ru = "Пельмени говяжьи"
        form = SimpleNamespace(changed_data=["name_ru"])
        model_admin.save_model(SimpleNamespace(user=self.admin), self.product, form, change=True)
        record = TranslationRecord.objects.get(field="name", language="ru")
        self.assertTrue(record.is_manual)
        self.assertEqual(record.translated_by, "admin")

    def test_retranslate_actions_are_offered(self):
        response = self.client.get("/admin/api/product/")
        html = response.content.decode()
        self.assertIn("retranslate_selected", html)
        self.assertIn("reset_manual_translations", html)
