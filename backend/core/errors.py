"""One JSON error shape for the whole API:

    {"error": {"code": "validation_error", "message": "...", "fields": {"title": [{"code": "...", "message": "..."}]}}}

Nothing about internals (tracebacks, SQL, file paths) is ever returned to the client.
"""

import logging

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404, JsonResponse
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

log = logging.getLogger(__name__)


def error_body(code, message, fields=None, **extra):
    err = {"code": code, "message": str(message)}
    if fields:
        err["fields"] = fields
    err.update(extra)
    return {"error": err}


def _flatten(detail, codes):
    """Turn DRF's nested ValidationError detail into {field: [{code, message}]}."""
    if isinstance(detail, dict):
        out = {}
        for key, value in detail.items():
            sub = _flatten(value, codes.get(key) if isinstance(codes, dict) else codes)
            out[key] = sub
        return out
    if isinstance(detail, list):
        items = []
        code_list = codes if isinstance(codes, list) else [codes] * len(detail)
        for value, code in zip(detail, code_list, strict=False):
            if isinstance(value, (dict, list)):
                items.append(_flatten(value, code))
            else:
                items.append({"code": code if isinstance(code, str) else "invalid", "message": str(value)})
        return items
    return [{"code": codes if isinstance(codes, str) else "invalid", "message": str(detail)}]


def exception_handler(exc, context):
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()
    elif isinstance(exc, DjangoValidationError):  # model-level validation that escaped a serializer
        from rest_framework.fields import get_error_detail
        exc = exceptions.ValidationError(get_error_detail(exc))

    response = drf_exception_handler(exc, context)
    if response is None:
        # Unhandled -> 500. Log server-side (no request body), return a generic message.
        log.exception("Unhandled API error on %s", getattr(context.get("request"), "path", "?"))
        return Response(error_body("server_error", "Internal server error."), status=500)

    if isinstance(exc, exceptions.ValidationError):
        detail = exc.detail
        codes = exc.get_codes()
        if isinstance(detail, dict):
            fields = _flatten(detail, codes)
            non_field = fields.pop("non_field_errors", None)
            if non_field:
                first = non_field[0]
                body = error_body(first["code"], first["message"], fields or None)
            else:
                body = error_body("validation_error", "Invalid input.", fields)
        else:
            items = _flatten(detail, codes)
            first = items[0] if items else {"code": "invalid", "message": "Invalid input."}
            body = error_body(first["code"], first["message"])
        response.data = body
        return response

    detail = getattr(exc, "detail", "Error")
    code = getattr(detail, "code", None) or getattr(exc, "default_code", "error")
    message = detail if isinstance(detail, str) else "Error"
    extra = {}
    if isinstance(exc, exceptions.PermissionDenied) and str(message).startswith("CSRF Failed"):
        code, message = "csrf_failed", "CSRF verification failed. Reload the page and try again."
    if isinstance(exc, exceptions.Throttled):
        code = "throttled"
        if exc.wait is not None:
            extra["retry_after"] = int(exc.wait)
    response.data = error_body(code, message, **extra)
    return response


def _is_api(request):
    return request.path.startswith("/api/")


def csrf_failure(request, reason=""):
    return JsonResponse(error_body("csrf_failed", "CSRF verification failed. Reload the page and try again."),
                        status=status.HTTP_403_FORBIDDEN)


def handler400(request, exception=None):
    return JsonResponse(error_body("bad_request", "Bad request."), status=400)


def handler403(request, exception=None):
    return JsonResponse(error_body("permission_denied", "Forbidden."), status=403)


def handler404(request, exception=None):
    return JsonResponse(error_body("not_found", "Not found."), status=404)


def handler500(request):
    return JsonResponse(error_body("server_error", "Internal server error."), status=500)
