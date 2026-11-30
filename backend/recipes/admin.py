from django.contrib import admin

from .models import Recipe


@admin.register(Recipe)
class RecipeAdmin(admin.ModelAdmin):
    list_display = ["title", "author", "category", "rating_avg", "rating_count", "is_hidden", "created_at"]
    list_filter = ["category", "is_hidden"]
    search_fields = ["title", "author__display_name", "author__email"]
    raw_id_fields = ["author"]
    readonly_fields = ["rating_sum", "rating_count", "rating_avg", "search_document", "content_lang"]
