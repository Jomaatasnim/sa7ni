import json
import re

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.images import ImageRejected, process_image
from core.permissions import is_admin

from .models import Category, Recipe

CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

MAX_TITLE = 100
MAX_SHORT = 60
MAX_ITEMS = 60
MAX_INGREDIENT = 300
MAX_STEP = 2000


def clean_text(value: str) -> str:
    return CONTROL.sub("", value or "").strip()


@extend_schema_field(serializers.ListField(child=serializers.CharField()))
class StringListField(serializers.Field):
    """An ordered list of non-empty strings. Accepts a JSON array, or a JSON-encoded string
    (that is how multipart/form-data requests send it)."""

    default_error_messages = {
        "not_a_list": "Expected a list of strings.",
        "too_many": "At most {max_items} items.",
        "item_too_long": "Each item must be at most {max_length} characters.",
    }

    def __init__(self, *, max_items=MAX_ITEMS, max_length=MAX_INGREDIENT, **kwargs):
        self.max_items = max_items
        self.max_length = max_length
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError:
                self.fail("not_a_list")
        if not isinstance(data, list) or not all(isinstance(x, str) for x in data):
            self.fail("not_a_list")
        items = [clean_text(x) for x in data]
        items = [x for x in items if x]
        if len(items) > self.max_items:
            self.fail("too_many", max_items=self.max_items)
        if any(len(x) > self.max_length for x in items):
            self.fail("item_too_long", max_length=self.max_length)
        return items

    def to_representation(self, value):
        return list(value or [])


class AuthorSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(source="display_name", read_only=True)


class RecipeListSerializer(serializers.ModelSerializer):
    author = AuthorSerializer(read_only=True)
    image = serializers.SerializerMethodField()
    rating_avg = serializers.SerializerMethodField()

    class Meta:
        model = Recipe
        fields = ["id", "title", "title_i18n", "author", "category", "image", "rating_avg", "rating_count",
                  "is_hidden", "created_at"]
        read_only_fields = fields

    def get_image(self, obj) -> str | None:
        return obj.image.url if obj.image else None

    def get_rating_avg(self, obj) -> float:
        return round(obj.rating_avg or 0, 1)


class RecipeDetailSerializer(RecipeListSerializer):
    my_rating = serializers.SerializerMethodField()
    is_favorite = serializers.SerializerMethodField()
    can_edit = serializers.SerializerMethodField()
    can_moderate = serializers.SerializerMethodField()
    ingredients = StringListField(read_only=True)
    steps = StringListField(read_only=True)

    class Meta(RecipeListSerializer.Meta):
        fields = RecipeListSerializer.Meta.fields + [
            "prep_time", "servings", "ingredients", "steps", "content_lang", "updated_at",
            "my_rating", "is_favorite", "can_edit", "can_moderate",
        ]
        read_only_fields = fields

    def _user(self):
        request = self.context.get("request")
        return getattr(request, "user", None)

    def get_my_rating(self, obj) -> int | None:
        if "my_rating" in self.context:
            return self.context["my_rating"]
        user = self._user()
        if not user or not user.is_authenticated:
            return None
        return obj.ratings.filter(user=user).values_list("value", flat=True).first()

    def get_is_favorite(self, obj) -> bool:
        if "is_favorite" in self.context:
            return self.context["is_favorite"]
        user = self._user()
        return bool(user and user.is_authenticated and obj.favorited_by.filter(user=user).exists())

    def get_can_edit(self, obj) -> bool:
        user = self._user()
        return bool(user and user.is_authenticated and (obj.author_id == user.id or is_admin(user)))

    def get_can_moderate(self, obj) -> bool:
        return is_admin(self._user())


class RecipeWriteSerializer(serializers.ModelSerializer):
    title = serializers.CharField(max_length=MAX_TITLE)
    category = serializers.ChoiceField(choices=Category.choices)
    prep_time = serializers.CharField(max_length=MAX_SHORT, required=False, allow_blank=True)
    servings = serializers.CharField(max_length=MAX_SHORT, required=False, allow_blank=True)
    ingredients = StringListField(max_length=MAX_INGREDIENT, required=False)
    steps = StringListField(max_length=MAX_STEP, required=False)
    image = serializers.FileField(required=False, allow_null=True, write_only=True, max_length=200)

    class Meta:
        model = Recipe
        fields = ["title", "category", "prep_time", "servings", "ingredients", "steps", "image"]

    def validate_title(self, value):
        value = clean_text(value)
        if not value:
            raise serializers.ValidationError("Enter a recipe title.", code="title_required")
        return value

    def validate_prep_time(self, value):
        value = clean_text(value)
        return "" if value in ("—", "-") else value

    validate_servings = validate_prep_time

    def validate_image(self, value):
        if value in (None, ""):
            return None
        try:
            return process_image(value)
        except ImageRejected as exc:
            raise serializers.ValidationError(exc.message, code=exc.code) from None

    def update(self, instance, validated):
        image = validated.pop("image", None)
        if "title" in validated and validated["title"] != instance.title:
            instance.title_i18n = {}  # an edited title is shown as typed (same rule as before)
        for k, v in validated.items():
            setattr(instance, k, v)
        if image is not None:
            instance._old_image_name = instance.image.name if instance.image else ""
            instance.image.save(image.name, image, save=False)
        instance.save()
        return instance

    def create(self, validated):
        image = validated.pop("image", None)
        recipe = Recipe(**validated)
        if image is not None:
            recipe.image.save(image.name, image, save=False)
        recipe.save()
        return recipe
