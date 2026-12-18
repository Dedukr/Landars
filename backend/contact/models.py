"""Messages customers send from the storefront's Contact page.

Every message is stored before anything is sent, so a mail or Telegram outage never
loses it: staff can always read it in the Django admin and tick it off there.
"""

from django.conf import settings
from django.db import models


class ContactMessage(models.Model):
    class Topic(models.TextChoices):
        ORDER = "order", "Order query"
        PRODUCT = "product", "Product question"
        DELIVERY = "delivery", "Delivery / shipping"
        RETURN = "return", "Returns / refunds"
        OTHER = "other", "Other"

    name = models.CharField(max_length=100)
    email = models.EmailField(max_length=254)
    topic = models.CharField(max_length=20, choices=Topic.choices)
    message = models.TextField(max_length=5000)
    # Site language the customer wrote from (en / ru / uk): staff may answer in it.
    language = models.CharField(max_length=5, blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="contact_messages",
        help_text="The signed-in customer who sent it, if any.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    emailed_at = models.DateTimeField(
        null=True, blank=True, help_text="When the message reached the support inbox."
    )
    is_handled = models.BooleanField(default=False, help_text="Tick once the customer has been answered.")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["is_handled", "created_at"])]

    def __str__(self):
        return f"{self.get_topic_display()} from {self.name} ({self.created_at:%Y-%m-%d %H:%M})"
