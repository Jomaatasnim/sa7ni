from django.contrib import admin

from .models import Translation


@admin.register(Translation)
class TranslationAdmin(admin.ModelAdmin):
    list_display = ["source_lang", "target_lang", "provider", "created_at"]
    search_fields = ["source_text", "translated_text"]
