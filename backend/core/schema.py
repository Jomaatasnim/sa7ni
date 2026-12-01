"""OpenAPI helpers: describe our session auth (cookie + CSRF header) in the generated schema."""

from drf_spectacular.extensions import OpenApiAuthenticationExtension


class SessionAuthScheme(OpenApiAuthenticationExtension):
    target_class = "core.auth.SessionAuthentication"
    name = "sessionAuth"

    def get_security_definition(self, auto_schema):
        return {"type": "apiKey", "in": "cookie", "name": "sa7ni_session",
                "description": "Session cookie from /api/v1/auth/login/. Unsafe methods also need the "
                               "X-CSRFToken header (value of the sa7ni_csrftoken cookie)."}
