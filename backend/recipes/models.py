import re
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class Category(models.TextChoices):
    BREAKFAST = "Breakfast"
    LUNCH = "Lunch"
    DINNER = "Dinner"
    DESSERTS = "Desserts"
    DRINKS = "Drinks"


def recipe_image_path(instance, filename):
    # filename is already random (core.images.process_image); never use the client's name.
    now = timezone.now()
    return f"recipes/{now:%Y/%m}/{filename}"


_FR = {"de", "le", "la", "les", "des", "du", "et", "un", "une", "dans", "pour", "avec", "sur", "au", "aux",
       "en", "l", "d", "gr", "ajouter", "mettre", "faire", "sel", "huile"}
_EN = {"the", "and", "with", "of", "to", "a", "in", "until", "add", "mix", "into", "then", "on", "for",
       "grams", "teaspoon", "oil", "salt"}
_WORD = re.compile(r"[a-zà-ÿœ]+")
_ARABIC = re.compile(r"[؀-ۿ]")


def detect_language(lines) -> str:
    """Same heuristic the front-end used (srcLang): Arabic script, else French vs English stop-words."""
    text = " ".join(lines)
    if _ARABIC.search(text):
        return "ar"
    fr = en = 0
    for w in _WORD.findall(text.lower()):
        fr += w in _FR
        en += w in _EN
    if fr == en:
        return "auto"
    return "fr" if fr > en else "en"


class RecipeQuerySet(models.QuerySet):
    def visible(self):
        return self.filter(is_hidden=False)

    def visible_to(self, user):
        """Public recipes, plus the user's own hidden ones; admins see everything."""
        from core.permissions import is_admin

        if is_admin(user):
            return self
        if user and user.is_authenticated:
            return self.filter(models.Q(is_hidden=False) | models.Q(author=user))
        return self.visible()

    def popular(self):
        return self.order_by("-rating_avg", "-rating_count", "-created_at", "id")


class Recipe(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=100)
    # Fixed en/fr/ar titles for the seeded recipes; cleared as soon as the title is edited.
    title_i18n = models.JSONField(default=dict, blank=True)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="recipes")
    category = models.CharField(max_length=16, choices=Category.choices)
    # Free text on purpose: the existing data is "25 min (cuisson 1 h 50, repos 1 h)", "6 Personnes"...
    prep_time = models.CharField(max_length=60, blank=True, default="")
    servings = models.CharField(max_length=60, blank=True, default="")
    image = models.ImageField(upload_to=recipe_image_path, blank=True, max_length=200)
    # Ordered lists of strings validated by the serializer (see README "Why JSON lists").
    ingredients = models.JSONField(default=list, blank=True)
    steps = models.JSONField(default=list, blank=True)
    content_lang = models.CharField(max_length=8, default="auto")

    # Denormalised rating aggregate. rating_sum/count start from the seed baseline for the
    # original recipes and are only ever changed with atomic F() updates (social.services).
    rating_sum = models.FloatField(default=0)
    rating_count = models.PositiveIntegerField(default=0)
    rating_avg = models.FloatField(default=0)

    is_hidden = models.BooleanField(default=False)
    seed_key = models.SlugField(max_length=60, unique=True, null=True, blank=True)
    seed_order = models.PositiveSmallIntegerField(null=True, blank=True, unique=True)
    # Lower-cased title + translated titles + author, indexed with pg_trgm (migration 0002).
    search_document = models.TextField(blank=True, default="", editable=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = RecipeQuerySet.as_manager()

    class Meta:
        ordering = ["-rating_avg", "-rating_count", "-created_at", "id"]
        indexes = [
            models.Index(fields=["category"], name="recipe_category_idx"),
            models.Index(fields=["author", "-created_at"], name="recipe_author_created_idx"),
            models.Index(fields=["-created_at"], name="recipe_created_idx"),
            models.Index(fields=["is_hidden", "-rating_avg", "-rating_count", "-created_at"],
                         name="recipe_popular_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(category__in=Category.values), name="recipe_category_valid"),
        ]

    def __str__(self):
        return self.title

    def build_search_document(self):
        parts = [self.title, *[v for v in (self.title_i18n or {}).values() if isinstance(v, str)]]
        if self.author_id:
            parts.append(self.author.display_name)
        return " ".join(p for p in parts if p).lower()[:2000]

    def save(self, *args, **kwargs):
        self.search_document = self.build_search_document()
        self.content_lang = detect_language([*self.ingredients, *self.steps])
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            kwargs["update_fields"] = set(update_fields) | {"search_document", "content_lang"}
        super().save(*args, **kwargs)
