from django.urls import include, path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("recipes", views.RecipeViewSet, basename="recipe")

urlpatterns = [
    path("", include(router.urls)),
    path("me/recipes/", views.MyRecipesView.as_view({"get": "list"}), name="me-recipes"),
    path("me/favorites/", views.MyFavoritesView.as_view({"get": "list"}), name="me-favorites"),
    path("me/stats/", views.MyStatsView.as_view(), name="me-stats"),
    path("me/import/", views.LegacyImportView.as_view(), name="me-import"),
]
