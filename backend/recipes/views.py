import hashlib
import json

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from core.pagination import Pagination
from core.permissions import IsAdmin, IsOwnerOrAdminOrReadOnly, is_admin
from notifications.services import notify, recipe_payload
from social.models import Favorite, Rating
from social.services import remove_rating, set_rating

from .cache import bump_recipes_version, recipes_version
from .models import Category, Recipe
from .serializers import RecipeDetailSerializer, RecipeListSerializer, RecipeWriteSerializer

MAX_SEARCH = 100


def apply_search(qs, term):
    term = (term or "").strip().lower()[:MAX_SEARCH]
    if not term:
        return qs
    if settings.IS_POSTGRES:
        # Substring match served by the pg_trgm GIN index, plus fuzzy word similarity for typos.
        return qs.filter(Q(search_document__contains=term) | Q(search_document__trigram_word_similar=term))
    return qs.filter(search_document__contains=term)


def delete_file_later(storage, name):
    if name:
        transaction.on_commit(lambda: storage.delete(name))


class RatingInput(serializers.Serializer):
    value = serializers.IntegerField(min_value=1, max_value=5)


RatingOutput = inline_serializer("RatingResult", {
    "rating_avg": serializers.FloatField(), "rating_count": serializers.IntegerField(),
    "my_rating": serializers.IntegerField(allow_null=True)})


@extend_schema(parameters=[
    OpenApiParameter("search", str, description="Title / author search (max 100 chars)"),
    OpenApiParameter("category", str, enum=Category.values),
    OpenApiParameter("hidden", str, enum=["only"], description="Admins: list hidden recipes"),
])
class RecipeViewSet(viewsets.ModelViewSet):
    """Recipes. Anyone may read public recipes; authors (or admins) edit and delete."""

    permission_classes = [IsOwnerOrAdminOrReadOnly]
    lookup_value_regex = "[0-9a-f-]{36}"
    http_method_names = ["get", "post", "patch", "put", "delete", "head", "options"]

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [AllowAny()]
        if self.action in ("hide", "unhide"):
            return [IsAuthenticated(), IsAdmin()]
        if self.action in ("rating", "favorite"):
            return [IsAuthenticated()]
        return [IsAuthenticated(), IsOwnerOrAdminOrReadOnly()]

    def get_throttles(self):
        if self.action in ("create", "update", "partial_update"):
            self.throttle_scope = "upload"
            return [*super().get_throttles(), ScopedRateThrottle()]
        return super().get_throttles()

    def get_queryset(self):
        qs = Recipe.objects.select_related("author")
        if self.action == "list":
            if self.request.query_params.get("hidden") == "only" and is_admin(self.request.user):
                qs = qs.filter(is_hidden=True)
            else:
                qs = qs.visible()
            category = self.request.query_params.get("category")
            if category:
                qs = qs.filter(category=category if category in Category.values else "__none__")
            return apply_search(qs, self.request.query_params.get("search")).popular()
        return qs.visible_to(self.request.user)

    def get_serializer_class(self):
        if self.action == "list":
            return RecipeListSerializer
        if self.action in ("create", "update", "partial_update"):
            return RecipeWriteSerializer
        return RecipeDetailSerializer

    # ---- list with a versioned cache (the list payload is identical for every user)
    def list(self, request, *args, **kwargs):
        cacheable = request.query_params.get("hidden") != "only"
        key = None
        if cacheable:
            params = sorted((k, v) for k, v in request.query_params.items())
            digest = hashlib.sha256(json.dumps(params).encode()).hexdigest()[:32]
            key = f"recipes:list:v{recipes_version()}:{digest}"
            data = cache.get(key)
            if data is not None:
                return Response(data)
        response = super().list(request, *args, **kwargs)
        if key and response.status_code == 200:
            cache.set(key, response.data, settings.RECIPE_LIST_CACHE_SECONDS)
        return response

    def _detail(self, recipe, status_code=200):
        recipe.refresh_from_db()
        ser = RecipeDetailSerializer(recipe, context=self.get_serializer_context())
        return Response(ser.data, status=status_code)

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        with transaction.atomic():
            recipe = ser.save(author=request.user)
            notify(request.user, "published", **recipe_payload(recipe))
        bump_recipes_version()
        return self._detail(recipe, status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        recipe = self.get_object()
        ser = self.get_serializer(recipe, data=request.data, partial=partial)
        ser.is_valid(raise_exception=True)
        with transaction.atomic():
            recipe = ser.save()
            delete_file_later(recipe.image.storage, getattr(recipe, "_old_image_name", ""))
            notify(request.user, "updated", **recipe_payload(recipe))
            if recipe.author_id != request.user.id:
                notify(recipe.author, "updated", by_admin=True, **recipe_payload(recipe))
        bump_recipes_version()
        return self._detail(recipe)

    def destroy(self, request, *args, **kwargs):
        recipe = self.get_object()
        payload = recipe_payload(recipe)
        with transaction.atomic():
            image_name = recipe.image.name if recipe.image else ""
            storage = recipe.image.storage
            author = recipe.author
            recipe.delete()
            delete_file_later(storage, image_name)
            notify(request.user, "deleted", **payload)
            if author.id != request.user.id:
                notify(author, "deleted", by_admin=True, **payload)
        bump_recipes_version()
        return Response(status=status.HTTP_204_NO_CONTENT)

    # ---- rating
    @extend_schema(request=RatingInput, responses={200: RatingOutput}, methods=["PUT"])
    @extend_schema(request=None, responses={200: RatingOutput}, methods=["DELETE"])
    @action(detail=True, methods=["put", "delete"])
    def rating(self, request, pk=None):
        recipe = self.get_object()
        if request.method == "DELETE":
            remove_rating(request.user, recipe)
            mine = None
        else:
            ser = RatingInput(data=request.data)
            ser.is_valid(raise_exception=True)
            mine = ser.validated_data["value"]
            previous = set_rating(request.user, recipe, mine)
            if previous != mine:
                notify(request.user, "rated", n=mine, **recipe_payload(recipe))
        recipe.refresh_from_db(fields=["rating_avg", "rating_count"])
        return Response({"rating_avg": round(recipe.rating_avg, 1), "rating_count": recipe.rating_count,
                         "my_rating": mine})

    # ---- favorite
    @extend_schema(request=None, responses={200: inline_serializer(
        "FavoriteResult", {"is_favorite": serializers.BooleanField()})})
    @action(detail=True, methods=["put", "delete"])
    def favorite(self, request, pk=None):
        recipe = self.get_object()
        if request.method == "DELETE":
            Favorite.objects.filter(user=request.user, recipe=recipe).delete()
            return Response({"is_favorite": False})
        _, created = Favorite.objects.get_or_create(user=request.user, recipe=recipe)
        if created:
            notify(request.user, "favorited", **recipe_payload(recipe))
        return Response({"is_favorite": True})

    # ---- moderation
    def _set_hidden(self, request, hidden):
        recipe = self.get_object()
        if recipe.is_hidden != hidden:
            recipe.is_hidden = hidden
            recipe.save(update_fields=["is_hidden", "updated_at"])
            bump_recipes_version()
            if recipe.author_id != request.user.id:
                notify(recipe.author, "hidden" if hidden else "unhidden", **recipe_payload(recipe))
        return self._detail(recipe)

    @extend_schema(request=None, responses={200: RecipeDetailSerializer})
    @action(detail=True, methods=["post"])
    def hide(self, request, pk=None):
        return self._set_hidden(request, True)

    @extend_schema(request=None, responses={200: RecipeDetailSerializer})
    @action(detail=True, methods=["post"])
    def unhide(self, request, pk=None):
        return self._set_hidden(request, False)


@extend_schema(parameters=[OpenApiParameter("search", str)])
class MyRecipesView(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Recipes I published (including any an admin has hidden), newest first."""

    permission_classes = [IsAuthenticated]
    serializer_class = RecipeListSerializer

    def get_queryset(self):
        qs = Recipe.objects.filter(author=self.request.user).select_related("author").order_by("-created_at")
        return apply_search(qs, self.request.query_params.get("search"))


@extend_schema(parameters=[OpenApiParameter("search", str)])
class MyFavoritesView(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Visible recipes I saved, most recently saved first."""

    permission_classes = [IsAuthenticated]
    serializer_class = RecipeListSerializer

    def get_queryset(self):
        qs = (Recipe.objects.visible().filter(favorited_by__user=self.request.user)
              .select_related("author").order_by("-favorited_by__created_at"))
        return apply_search(qs, self.request.query_params.get("search"))


class MyStatsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: inline_serializer("Stats", {
        "recipes": serializers.IntegerField(), "saved": serializers.IntegerField(),
        "reviews": serializers.IntegerField()})})
    def get(self, request):
        user = request.user
        return Response({
            "recipes": Recipe.objects.filter(author=user).count(),
            "saved": Favorite.objects.filter(user=user, recipe__is_hidden=False).count(),
            "reviews": Rating.objects.filter(user=user).count(),
        })


class LegacyImportView(APIView):
    """One-time migration of an existing user's localStorage data (recipes, favorites, ratings).

    multipart/form-data: `data` = JSON {base, recipes:[{title, category, prep_time, servings,
    ingredients, steps, image:"image_0"}], favorites:[legacyIndex], ratings:{legacyIndex: 1..5}}
    plus one file field per photo (image_0, image_1...). Send an empty `data` to decline.
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "import"

    @extend_schema(request={"multipart/form-data": inline_serializer("LegacyImport", {
        "data": serializers.CharField()})}, responses={200: dict, 409: dict})
    def post(self, request):
        from core.errors import error_body

        from .importer import parse_payload, run_import

        payload = parse_payload(request.data.get("data", "{}"))
        files = {k: f for k, f in request.FILES.items() if k.startswith("image_")}
        result = run_import(request.user, payload, files)
        if result is None:
            return Response(error_body("already_imported", "Your data was already imported."),
                            status=status.HTTP_409_CONFLICT)
        return Response(result)
