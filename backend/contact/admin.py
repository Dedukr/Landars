from django.contrib import admin

from .models import ContactMessage


@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ("created_at", "name", "email", "topic", "language", "emailed_at", "is_handled")
    list_filter = ("is_handled", "topic", "language", "created_at")
    list_editable = ("is_handled",)
    search_fields = ("name", "email", "message")
    date_hierarchy = "created_at"
    readonly_fields = ("name", "email", "topic", "message", "language", "user", "created_at", "emailed_at")
    fields = ("created_at", "name", "email", "user", "topic", "language", "message", "emailed_at", "is_handled")
    actions = ("mark_handled",)

    @admin.action(description="Mark selected messages as answered")
    def mark_handled(self, request, queryset):
        updated = queryset.update(is_handled=True)
        self.message_user(request, f"{updated} message(s) marked as answered.")

    def has_add_permission(self, request):
        return False  # messages come from the Contact page only
