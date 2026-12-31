"""Deliver Contact-page messages to the team: the support inbox and the Telegram chat."""

from __future__ import annotations

import html
import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.urls import reverse
from django.utils import timezone

logger = logging.getLogger(__name__)

EMAIL_MAX_RETRIES = 6
# The task's own retries are over well within the first hour.
REQUEUE_AFTER = timedelta(hours=1)
REQUEUE_FOR = timedelta(days=7)
REQUEUE_LIMIT = 50
LANGUAGE_NAMES = {"en": "English", "ru": "Russian", "uk": "Ukrainian"}


def contact_recipients() -> list[str]:
    from account.email_utils import SUPPORT_EMAIL

    configured = getattr(settings, "CONTACT_FORM_RECIPIENTS", None) or []
    return [address for address in configured if address] or [SUPPORT_EMAIL]


def admin_message_url(message) -> str:
    site_url = (getattr(settings, "SITE_URL", None) or "").rstrip("/")
    if not site_url:
        return ""
    return f"{site_url}{reverse('admin:contact_contactmessage_change', args=[message.pk])}"


@shared_task(bind=True, max_retries=EMAIL_MAX_RETRIES, ignore_result=True)
def send_contact_message_email_task(self, message_id: int) -> None:
    """Mail the message to the support inbox; replying answers the customer directly."""
    from account.email_utils import send_templated_email
    from account.tasks import email_retry_delay

    from .models import ContactMessage

    message = ContactMessage.objects.filter(pk=message_id).first()
    if message is None:
        logger.error("Contact message %s not found for email task", message_id)
        return
    if message.emailed_at:
        return  # already delivered (a retried task after a lost acknowledgement)

    sent = send_templated_email(
        to=contact_recipients(),
        subject=f"Contact form: {message.get_topic_display()} - {message.name}",
        template_base="contact_message",
        context={
            "message": message,
            "language_name": LANGUAGE_NAMES.get(message.language, message.language or "unknown"),
            "admin_url": admin_message_url(message),
        },
        from_email=getattr(settings, "SUPPORT_FROM_EMAIL", None) or None,
        reply_to=[message.email],
    )
    if sent:
        ContactMessage.objects.filter(pk=message.pk).update(emailed_at=timezone.now())
        return
    if self.request.retries >= EMAIL_MAX_RETRIES:
        logger.error(
            "Contact message %s was not emailed after %s attempts; it stays in the admin",
            message_id,
            self.request.retries + 1,
        )
        return
    raise self.retry(countdown=email_retry_delay(self.request.retries))


@shared_task(ignore_result=True)
def requeue_unsent_contact_messages_task() -> None:
    """Mail messages whose email never went out (broker down, worker replaced, long outage)."""
    from .models import ContactMessage

    now = timezone.now()
    pks = list(
        ContactMessage.objects.filter(
            emailed_at__isnull=True,
            is_handled=False,
            created_at__lt=now - REQUEUE_AFTER,
            created_at__gt=now - REQUEUE_FOR,
        )
        .order_by("created_at")
        .values_list("pk", flat=True)[:REQUEUE_LIMIT]
    )
    for pk in pks:
        send_contact_message_email_task.delay(pk)
    if pks:
        logger.warning("Contact form: %d unsent message(s) queued again", len(pks))


def format_contact_message_for_telegram(message) -> str:
    preview = message.message if len(message.message) <= 700 else f"{message.message[:700]}…"
    lines = [
        "✉️ <b>New message from the Contact page</b>",
        "",
        f"<b>Topic:</b> {html.escape(message.get_topic_display())}",
        f"<b>From:</b> {html.escape(message.name)} &lt;{html.escape(message.email)}&gt;",
        f"<b>Site language:</b> {html.escape(LANGUAGE_NAMES.get(message.language, message.language or '-'))}",
        "",
        html.escape(preview),
    ]
    url = admin_message_url(message)
    if url:
        lines += ["", f'<a href="{html.escape(url)}">Open in admin</a>']
    lines += ["", "Reply to the email in the support inbox to answer the customer."]
    return "\n".join(lines)


@shared_task(bind=True, max_retries=3, default_retry_delay=30, ignore_result=True)
def send_contact_message_telegram_task(self, message_id: int) -> None:
    """Announce the message in the staff Telegram chat (same switch as order alerts)."""
    from notifications.services.telegram import send_telegram_message

    from .models import ContactMessage

    if not getattr(settings, "TELEGRAM_ORDER_ALERTS_ENABLED", False):
        return
    message = ContactMessage.objects.filter(pk=message_id).first()
    if message is None:
        return
    ok, _message_id, error, retriable = send_telegram_message(format_contact_message_for_telegram(message))
    if not ok and retriable and self.request.retries < self.max_retries:
        raise self.retry()
    if not ok:
        logger.warning("Telegram alert for contact message %s not sent: %s", message_id, error)
