from django.apps import AppConfig


class LocalizationConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "localization"
    verbose_name = "Translations"

    def ready(self):
        from . import signals  # noqa: F401  (connects the auto-translation hooks)
