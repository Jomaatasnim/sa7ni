from csp.decorators import csp_update
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerSplitView
from rest_framework.permissions import AllowAny

from core.permissions import IsAdmin
from core.views import ConfigView, healthz
from support.views import SupportView
from translations.views import TranslateView

docs_perm = [AllowAny] if settings.API_DOCS_PUBLIC else [IsAdmin]

api_v1 = [
    path("auth/", include("accounts.urls")),
    path("", include("recipes.urls")),
    path("notifications/", include("notifications.urls")),
    path("translate/", TranslateView.as_view(), name="translate"),
    path("support/", SupportView.as_view(), name="support"),
    path("config/", ConfigView.as_view(), name="config"),
    path("schema/", SpectacularAPIView.as_view(permission_classes=docs_perm), name="schema"),
    # Swagger UI injects a <style> element: allow inline *styles* (never scripts) on this page only.
    path("docs/", csp_update({"style-src": ["'unsafe-inline'"]})(
        SpectacularSwaggerSplitView.as_view(url_name="schema", permission_classes=docs_perm)), name="docs"),
]

urlpatterns = [
    path("api/v1/", include(api_v1)),
    path(settings.ADMIN_URL, admin.site.urls),
    path("healthz", healthz),
]

if settings.DEBUG:  # production media is served by nginx
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

handler400 = "core.errors.handler400"
handler403 = "core.errors.handler403"
handler404 = "core.errors.handler404"
handler500 = "core.errors.handler500"
