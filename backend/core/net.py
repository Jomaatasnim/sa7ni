"""Client IP resolution that only trusts X-Forwarded-For when we sit behind known proxies."""

from django.conf import settings


def client_ip(request) -> str:
    """Return the client IP. With DJANGO_NUM_PROXIES=N, take the N-th address from the right of
    X-Forwarded-For (the one appended by our outermost trusted proxy); never trust it otherwise."""
    remote = request.META.get("REMOTE_ADDR", "") or ""
    num = getattr(settings, "NUM_PROXIES", 0)
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if num and xff:
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        if parts:
            return parts[-min(num, len(parts))]
    return remote
