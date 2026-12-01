from django.conf import settings
from django.http import JsonResponse
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView


class ConfigView(APIView):
    """Public, non-sensitive settings the front-end needs."""

    permission_classes = [AllowAny]

    @extend_schema(responses={200: dict})
    def get(self, request):
        from recipes.models import Category  # local import: avoid app-loading order issues

        return Response({
            "debug": settings.DEBUG,
            "categories": [c.value for c in Category],
            "max_image_bytes": settings.IMAGE_MAX_UPLOAD_BYTES,
            "languages": [code for code, _ in settings.LANGUAGES],
        })


def healthz(request):
    return JsonResponse({"status": "ok"})
