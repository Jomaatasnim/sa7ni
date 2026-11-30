from django.utils.cache import patch_cache_control, patch_vary_headers


class ApiCacheControlMiddleware:
    """API responses are per-user: never let shared caches keep them, but allow the browser to
    revalidate with the ETag added by ConditionalGetMiddleware (cheap 304s)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith("/api/"):
            if not response.has_header("Cache-Control"):
                patch_cache_control(response, private=True, no_cache=True)
            patch_vary_headers(response, ("Cookie", "Accept-Language"))
        return response
