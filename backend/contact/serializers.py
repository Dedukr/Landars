from django.utils.translation import gettext, gettext_lazy
from rest_framework import serializers

from account.email_normalization import normalize_email
from account.latin_validation import latin_script_error

from .models import ContactMessage

MESSAGE_MIN_LENGTH = 10


class ContactMessageSerializer(serializers.Serializer):
    """What the Contact form sends. Messages reach the customer in the site language."""

    name = serializers.CharField(
        max_length=100,
        error_messages={
            "blank": gettext_lazy("Please enter your name."),
            "required": gettext_lazy("Please enter your name."),
            "max_length": gettext_lazy("Please keep your name under %(max_length)s characters."),
        },
    )
    email = serializers.EmailField(
        max_length=254,
        error_messages={
            "blank": gettext_lazy("Please enter your email address."),
            "required": gettext_lazy("Please enter your email address."),
            "invalid": gettext_lazy("Please enter a valid email address."),
        },
    )
    topic = serializers.ChoiceField(
        choices=ContactMessage.Topic.choices,
        error_messages={
            "blank": gettext_lazy("Please choose a topic."),
            "required": gettext_lazy("Please choose a topic."),
            "invalid_choice": gettext_lazy("Please choose a topic."),
        },
    )
    message = serializers.CharField(
        max_length=5000,
        error_messages={
            "blank": gettext_lazy("Please write your message."),
            "required": gettext_lazy("Please write your message."),
            "max_length": gettext_lazy("Please keep your message under %(max_length)s characters."),
        },
    )
    # Hidden from people; bots that fill every field give themselves away.
    website = serializers.CharField(required=False, allow_blank=True, max_length=200)

    # Names and emails are Latin-only across the site (orders, shipping labels, invoices);
    # the message itself may be written in any language.

    def validate_name(self, value: str) -> str:
        value = " ".join(value.split())  # also drops line breaks (it goes into a subject line)
        if not value:
            raise serializers.ValidationError(gettext("Please enter your name."))
        error = latin_script_error(value)
        if error:
            raise serializers.ValidationError(str(error))
        return value

    def validate_email(self, value: str) -> str:
        error = latin_script_error(value)
        if error:
            raise serializers.ValidationError(str(error))
        return normalize_email(value) or value.strip()

    def validate_message(self, value: str) -> str:
        value = value.strip()
        if len(value) < MESSAGE_MIN_LENGTH:
            raise serializers.ValidationError(
                gettext("Please tell us a little more (at least %(count)d characters).")
                % {"count": MESSAGE_MIN_LENGTH}
            )
        return value
