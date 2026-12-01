"""One-time import of the data an existing user kept in localStorage before the back-end existed.

Old front-end indexes: 0..BASE-1 are the seeded recipes in their original order (`seed_order`),
BASE.. are the user's own recipes (`sa7ni_mine:<email>`) in order. BASE was 18 in the last version
(12 in older ones; the 6 extra seed recipes were appended, so lower indexes never moved).
"""

import json

from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework import serializers

from notifications.services import notify
from social.models import Favorite
from social.services import set_rating

from .cache import bump_recipes_version
from .models import Category, Recipe
from .serializers import RecipeWriteSerializer

SEED_COUNT = 18
MAX_RECIPES = 50
MAX_REFS = 500


class LegacyRecipe(serializers.Serializer):
    title = serializers.CharField(max_length=200, allow_blank=True)
    category = serializers.CharField(max_length=40, required=False, allow_blank=True)
    prep_time = serializers.CharField(max_length=200, required=False, allow_blank=True)
    servings = serializers.CharField(max_length=200, required=False, allow_blank=True)
    ingredients = serializers.ListField(child=serializers.CharField(max_length=5000, allow_blank=True),
                                        required=False, max_length=200)
    steps = serializers.ListField(child=serializers.CharField(max_length=10000, allow_blank=True),
                                  required=False, max_length=200)
    image = serializers.CharField(max_length=40, required=False, allow_blank=True, allow_null=True)


class LegacyPayload(serializers.Serializer):
    base = serializers.IntegerField(min_value=0, max_value=1000, default=SEED_COUNT)
    recipes = LegacyRecipe(many=True, required=False, max_length=MAX_RECIPES)
    favorites = serializers.ListField(child=serializers.IntegerField(min_value=0, max_value=100000),
                                      required=False, max_length=MAX_REFS)
    ratings = serializers.DictField(child=serializers.IntegerField(min_value=1, max_value=5), required=False)

    def validate_ratings(self, value):
        if len(value) > MAX_REFS:
            raise serializers.ValidationError("Too many ratings.")
        try:
            return {int(k): v for k, v in value.items()}
        except ValueError:
            raise serializers.ValidationError("Rating keys must be integers.") from None


def parse_payload(raw):
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except ValueError:
            raise serializers.ValidationError({"data": ["Invalid JSON."]}) from None
    ser = LegacyPayload(data=raw or {})
    ser.is_valid(raise_exception=True)
    return ser.validated_data


def run_import(user, payload, files):
    base = payload["base"]
    result = {"recipes": 0, "favorites": 0, "ratings": 0, "skipped": 0}
    created = []
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=user.pk)
        if user.legacy_import_done:
            return None
        for item in payload.get("recipes", []):
            data = {
                "title": item["title"][:100],
                "category": item.get("category") if item.get("category") in Category.values else Category.DINNER,
                "prep_time": (item.get("prep_time") or "")[:60],
                "servings": (item.get("servings") or "")[:60],
                "ingredients": [x[:300] for x in item.get("ingredients", [])][:60],
                "steps": [x[:2000] for x in item.get("steps", [])][:60],
            }
            ref = item.get("image")
            if ref and ref in files:
                data["image"] = files[ref]
            ser = RecipeWriteSerializer(data=data)
            if not ser.is_valid() and "image" in data:  # keep the recipe even if its photo is unusable
                data.pop("image")
                ser = RecipeWriteSerializer(data=data)
            if ser.is_valid():
                created.append(ser.save(author=user))
                result["recipes"] += 1
            else:
                created.append(None)
                result["skipped"] += 1

        seeds = {r.seed_order: r for r in Recipe.objects.filter(seed_order__isnull=False)}

        def resolve(idx):
            if idx < min(base, SEED_COUNT):
                return seeds.get(idx)
            if idx >= base and idx - base < len(created):
                return created[idx - base]
            return None

        for idx in payload.get("favorites", []):
            recipe = resolve(idx)
            if recipe is not None and not recipe.is_hidden:
                result["favorites"] += Favorite.objects.get_or_create(user=user, recipe=recipe)[1]
        for idx, value in payload.get("ratings", {}).items():
            recipe = resolve(idx)
            if recipe is not None and not recipe.is_hidden:
                set_rating(user, recipe, value)
                result["ratings"] += 1

        user.legacy_import_done = True
        user.save(update_fields=["legacy_import_done"])
        if result["recipes"] or result["favorites"] or result["ratings"]:
            notify(user, "imported", **{k: result[k] for k in ("recipes", "favorites", "ratings")})
    bump_recipes_version()
    return result
