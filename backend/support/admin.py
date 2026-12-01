from django.contrib import admin

from .models import SupportMessage


@admin.register(SupportMessage)
class SupportMessageAdmin(admin.ModelAdmin):
    list_display = ["id", "email", "created_at", "emailed", "handled"]
    list_filter = ["handled", "emailed"]
    search_fields = ["email", "message"]
    readonly_fields = ["user", "email", "message", "language", "created_at", "emailed"]
