from django.http import JsonResponse

from core.errors import error_body


def lockout_response(request, original_response, credentials, *args, **kwargs):
    """django-axes lockout -> our JSON error shape (HTTP 429)."""
    return JsonResponse(
        error_body("locked_out", "Too many failed login attempts. Try again later."), status=429
    )
