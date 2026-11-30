from rest_framework.authentication import SessionAuthentication as DRFSessionAuthentication


class SessionAuthentication(DRFSessionAuthentication):
    """DRF's session auth answers 403 to anonymous users because it sends no WWW-Authenticate
    challenge. Returning a challenge value makes DRF answer 401, which the SPA uses to show login."""

    def authenticate_header(self, request):
        return 'Session realm="api"'
