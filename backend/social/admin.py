from django.contrib import admin

from .models import Favorite, Rating


@admin.register(Rating)
class RatingAdmin(admin.ModelAdmin):
    list_display = ["user", "recipe", "value", "updated_at"]
    raw_id_fields = ["user", "recipe"]


@admin.register(Favorite)
class FavoriteAdmin(admin.ModelAdmin):
    list_display = ["user", "recipe", "created_at"]
    raw_id_fields = ["user", "recipe"]
