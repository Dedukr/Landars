import logging

from django.db import transaction
from rest_framework import status
from rest_framework.exceptions import Throttled
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from account.api_errors import error_response, throttled_message
from localization.languages import normalize_language

from .models import ContactMessage
from .serializers import ContactMessageSerializer
from .tasks import send_contact_message_email_task, send_contact_message_telegram_task
from .throttles import ContactEmailThrottle, ContactIpThrottle

logger = logging.getLogger(__name__)


class ContactMessageView(APIView):
    """POST /api/contact/: a message from the Contact page to the support team.

    The message is saved first, then mailed to the support inbox (reply-to: the customer)
    and announced in the staff Telegram chat by Celery, so a slow or failing mail server
    never makes the customer wait or lose their message. Errors come back in the site
    language as ``{"error", "code", "fields": {field: message}}``.
    """

    permission_classes = [AllowAny]
    throttle_classes = [ContactIpThrottle, ContactEmailThrottle]

    def post(self, request):
        serializer = ContactMessageSerializer(data=request.data)
        if not serializer.is_valid():
            fields = {
                name: str(errors[0]) if isinstance(errors, list) and errors else str(errors)
                for name, errors in serializer.errors.items()
                if name != "website"
            }
            first = next(iter(fields.values()), "")
            return error_response(
                request, first, code="invalid", status_code=status.HTTP_400_BAD_REQUEST, fields=fields
            )

        data = serializer.validated_data
        if data.get("website"):
            # A bot filled the hidden field: pretend it worked, keep nothing.
            logger.info("Contact form honeypot triggered; message dropped")
            return Response({"ok": True}, status=status.HTTP_201_CREATED)

        user = request.user if getattr(request.user, "is_authenticated", False) else None
        message = ContactMessage.objects.create(
            name=data["name"],
            email=data["email"],
            topic=data["topic"],
            message=data["message"],
            language=normalize_language(getattr(request, "site_language", "")) or "",
            user=user,
        )
        transaction.on_commit(lambda: self._queue(send_contact_message_email_task, message.pk))
        transaction.on_commit(lambda: self._queue(send_contact_message_telegram_task, message.pk))
        return Response({"ok": True}, status=status.HTTP_201_CREATED)

    @staticmethod
    def _queue(task, message_id: int) -> None:
        try:
            task.delay(message_id)
        except Exception:  # broker down: the message is saved, the hourly requeue mails it later
            logger.exception("Contact message %s: could not queue a delivery task", message_id)

    def handle_exception(self, exc):
        if isinstance(exc, Throttled):
            wait = max(1, int(exc.wait or 60))
            response = error_response(
                self.request,
                throttled_message(wait),
                code="rate_limited",
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                retry_after=wait,
            )
            response["Retry-After"] = str(wait)
            return response
        return super().handle_exception(exc)
