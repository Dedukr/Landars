from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .models import ContactMessage
from .tasks import (
    format_contact_message_for_telegram,
    requeue_unsent_contact_messages_task,
    send_contact_message_email_task,
    send_contact_message_telegram_task,
)

URL = "/api/contact/"
VALID = {
    "name": "Olena Kovalenko",
    "email": "Olena@Example.com",
    "topic": "order",
    "message": "Где мой заказ LF-1042? Хочу уточнить дату доставки.",
}
LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


@override_settings(CACHES=LOCMEM_CACHE, CONTACT_FORM_RECIPIENTS=["team@example.com"])
class ContactMessageApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        email_task = mock.patch("contact.views.send_contact_message_email_task")
        telegram_task = mock.patch("contact.views.send_contact_message_telegram_task")
        self.email_task = email_task.start()
        self.telegram_task = telegram_task.start()
        self.addCleanup(mock.patch.stopall)

    def post(self, data, **headers):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(URL, data, format="json", **headers)

    def test_a_valid_message_is_stored_and_both_deliveries_queued(self):
        response = self.post(VALID, HTTP_X_SITE_LANGUAGE="ru")
        self.assertEqual(response.status_code, 201, response.content)
        message = ContactMessage.objects.get()
        self.assertEqual(message.email, "olena@example.com")
        self.assertEqual(message.language, "ru")
        self.assertEqual(message.message, VALID["message"])  # written in any language, kept as is
        self.assertIsNone(message.user)
        self.email_task.delay.assert_called_once_with(message.pk)
        self.telegram_task.delay.assert_called_once_with(message.pk)

    def test_a_signed_in_customer_is_linked(self):
        user = get_user_model().objects.create_user(
            email="buyer@example.com", password="Secret-pass-123", first_name="Ivan", surname="Petrenko"
        )
        self.client.force_authenticate(user)
        self.assertEqual(self.post(VALID).status_code, 201)
        self.assertEqual(ContactMessage.objects.get().user, user)

    def test_field_errors_come_back_per_field_in_the_site_language(self):
        response = self.post(
            {"name": "Олена", "email": "not-an-email", "topic": "", "message": "hi"},
            HTTP_X_SITE_LANGUAGE="en",
        )
        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertEqual(body["code"], "invalid")
        self.assertEqual(set(body["fields"]), {"name", "email", "topic", "message"})
        self.assertEqual(body["fields"]["name"], "Use Latin characters only")
        self.assertIn("at least 10 characters", body["fields"]["message"])
        self.assertEqual(body["error"], next(iter(body["fields"].values())))
        self.assertFalse(ContactMessage.objects.exists())
        self.email_task.delay.assert_not_called()

    def test_a_cyrillic_email_is_refused_like_on_the_rest_of_the_site(self):
        response = self.post({**VALID, "email": "олена@пошта.укр"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("email", response.json()["fields"])

    def test_line_breaks_in_the_name_cannot_reach_the_email_subject(self):
        self.assertEqual(self.post({**VALID, "name": "Olena\r\nBcc: x@evil.test"}).status_code, 201)
        self.assertEqual(ContactMessage.objects.get().name, "Olena Bcc: x@evil.test")

    def test_too_long_texts_are_refused_with_the_limit(self):
        response = self.post(
            {**VALID, "name": "A" * 101, "message": "a" * 5001}, HTTP_X_SITE_LANGUAGE="ru"
        )
        self.assertEqual(response.status_code, 400)
        fields = response.json()["fields"]
        self.assertEqual(fields["name"], "Имя должно быть короче 100 символов.")
        self.assertEqual(fields["message"], "Сообщение должно быть короче 5000 символов.")

    def test_a_broker_outage_does_not_fail_the_saved_message(self):
        self.email_task.delay.side_effect = ConnectionError("broker down")
        with self.assertLogs("contact.views", level="ERROR"):
            response = self.post(VALID)
        self.assertEqual(response.status_code, 201)
        message = ContactMessage.objects.get()
        self.telegram_task.delay.assert_called_once_with(message.pk)

    def test_the_honeypot_drops_bot_messages_silently(self):
        response = self.post({**VALID, "website": "http://spam.test"})
        self.assertEqual(response.status_code, 201)
        self.assertFalse(ContactMessage.objects.exists())
        self.email_task.delay.assert_not_called()

    @override_settings(CONTACT_FORM_RATE_LIMIT="100/hour", CONTACT_FORM_EMAIL_RATE_LIMIT="2/hour")
    def test_repeated_messages_are_throttled_with_a_readable_answer(self):
        self.assertEqual(self.post(VALID).status_code, 201)
        self.assertEqual(self.post(VALID).status_code, 201)
        response = self.post(VALID, HTTP_X_SITE_LANGUAGE="en")
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json()["code"], "rate_limited")
        self.assertIn("Too many attempts", response.json()["error"])
        self.assertTrue(response["Retry-After"])
        # Another address from the same client is still allowed (per-IP limit is higher).
        self.assertEqual(self.post({**VALID, "email": "other@example.com"}).status_code, 201)


@override_settings(CONTACT_FORM_RECIPIENTS=["team@example.com"], SITE_URL="https://shop.example")
class ContactDeliveryTests(TestCase):
    def setUp(self):
        self.message = ContactMessage.objects.create(
            name="Olena Kovalenko",
            email="olena@example.com",
            topic="delivery",
            message="Can you deliver <b>on Saturday</b>?\nThanks!",
            language="uk",
        )

    def test_the_message_is_mailed_to_the_team_with_the_customer_as_reply_to(self):
        send_contact_message_email_task.apply(args=[self.message.pk])
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(email.to, ["team@example.com"])
        self.assertEqual(email.reply_to, ["olena@example.com"])
        self.assertIn("Delivery / shipping", email.subject)
        self.assertIn("Olena Kovalenko", email.subject)
        self.assertIn("Can you deliver <b>on Saturday</b>?", email.body)
        self.assertIn("Ukrainian", email.body)
        html = email.alternatives[0][0]
        self.assertIn("&lt;b&gt;on Saturday&lt;/b&gt;", html)  # customer text is escaped
        self.assertIn(f"/admin/contact/contactmessage/{self.message.pk}/change/", html)
        self.message.refresh_from_db()
        self.assertIsNotNone(self.message.emailed_at)

        send_contact_message_email_task.apply(args=[self.message.pk])  # a retried task
        self.assertEqual(len(mail.outbox), 1)

    def test_without_configured_recipients_it_goes_to_the_support_address(self):
        with override_settings(CONTACT_FORM_RECIPIENTS=[]):
            send_contact_message_email_task.apply(args=[self.message.pk])
        self.assertEqual(mail.outbox[0].to, ["support@landarsfood.com"])

    def test_a_failed_send_is_retried_and_not_marked_as_emailed(self):
        with mock.patch("account.email_utils.send_templated_email", return_value=False), mock.patch(
            "contact.tasks.send_contact_message_email_task.retry", side_effect=RuntimeError("retry")
        ) as retry:
            with self.assertRaises(RuntimeError):
                send_contact_message_email_task.apply(args=[self.message.pk], throw=True)
        retry.assert_called_once()
        self.message.refresh_from_db()
        self.assertIsNone(self.message.emailed_at)

    def test_only_old_unsent_unanswered_messages_are_queued_again(self):
        def add(age, **extra):
            row = ContactMessage.objects.create(
                name="Olena", email="olena@example.com", topic="order", message="Hello there", **extra
            )
            ContactMessage.objects.filter(pk=row.pk).update(created_at=timezone.now() - age)
            return row

        lost = add(timedelta(hours=2))
        add(timedelta(minutes=5))  # its own retries are still running
        add(timedelta(days=30))
        add(timedelta(hours=2), emailed_at=timezone.now())
        add(timedelta(hours=2), is_handled=True)
        with mock.patch("contact.tasks.send_contact_message_email_task.delay") as delay:
            requeue_unsent_contact_messages_task()
        delay.assert_called_once_with(lost.pk)

    def test_the_telegram_alert_escapes_customer_text(self):
        text = format_contact_message_for_telegram(self.message)
        self.assertIn("&lt;b&gt;on Saturday&lt;/b&gt;", text)
        self.assertIn("Delivery / shipping", text)
        self.assertIn(f"/admin/contact/contactmessage/{self.message.pk}/change/", text)

    @override_settings(TELEGRAM_ORDER_ALERTS_ENABLED=True)
    def test_the_telegram_alert_is_sent_when_alerts_are_on(self):
        with mock.patch(
            "notifications.services.telegram.send_telegram_message", return_value=(True, "1", "", False)
        ) as send:
            send_contact_message_telegram_task.apply(args=[self.message.pk])
        send.assert_called_once()

    @override_settings(TELEGRAM_ORDER_ALERTS_ENABLED=False)
    def test_no_telegram_alert_when_alerts_are_off(self):
        with mock.patch("notifications.services.telegram.send_telegram_message") as send:
            send_contact_message_telegram_task.apply(args=[self.message.pk])
        send.assert_not_called()
