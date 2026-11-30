import logging

from django.conf import settings
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.utils.decorators import method_decorator
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.views.decorators.debug import sensitive_post_parameters
from django.middleware.csrf import get_token
from django.contrib.auth import password_validation
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.errors import error_body
from core.throttles import IPScopedThrottle
from notifications.services import notify

from .models import User
from .serializers import (
    ChangePasswordSerializer,
    LoginSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetSerializer,
    RegisterSerializer,
    UserSerializer,
)

log = logging.getLogger(__name__)

# DRF wraps APIView in csrf_exempt and only enforces CSRF for *authenticated* session users.
# Login / register / reset are anonymous, so we enforce CSRF on them explicitly (prevents login CSRF).
anon_csrf = method_decorator(csrf_protect, name="dispatch")
sensitive = method_decorator(sensitive_post_parameters("password", "new_password", "current_password"), name="dispatch")


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfView(APIView):
    """Sets the CSRF cookie. Call once before the first unsafe request."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(responses={200: inline_serializer("Csrf", {"csrf_token": serializers.CharField()})})
    def get(self, request):
        return Response({"csrf_token": get_token(request)})


@anon_csrf
@sensitive
class RegisterView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [IPScopedThrottle]
    throttle_scope = "register"

    @extend_schema(request=RegisterSerializer, responses={201: UserSerializer})
    def post(self, request):
        ser = RegisterSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = ser.save()
        login(request._request, user, backend="django.contrib.auth.backends.ModelBackend")
        notify(user, "welcome", name=user.display_name)
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


@anon_csrf
@sensitive
class LoginView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [IPScopedThrottle]
    throttle_scope = "login"

    @extend_schema(request=LoginSerializer, responses={200: UserSerializer})
    def post(self, request):
        ser = LoginSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = authenticate(request._request, email=ser.validated_data["email"].lower(),
                            password=ser.validated_data["password"])
        if user is None:
            # Same answer for unknown email and wrong password (no account enumeration).
            # If axes locked the pair, AxesMiddleware swaps this for a 429 "locked_out".
            return Response(error_body("invalid_credentials", "Wrong email or password."),
                            status=status.HTTP_400_BAD_REQUEST)
        login(request._request, user)
        return Response(UserSerializer(user).data)


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        logout(request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: UserSerializer})
    def get(self, request):
        return Response(UserSerializer(request.user).data)


@sensitive
class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [IPScopedThrottle]
    throttle_scope = "password_change"

    @extend_schema(request=ChangePasswordSerializer, responses={204: None})
    def post(self, request):
        ser = ChangePasswordSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        request.user.set_password(ser.validated_data["new_password"])
        request.user.save(update_fields=["password"])
        update_session_auth_hash(request._request, request.user)  # stay logged in, other sessions end
        return Response(status=status.HTTP_204_NO_CONTENT)


@anon_csrf
class PasswordResetView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [IPScopedThrottle]
    throttle_scope = "password_reset"

    @extend_schema(request=PasswordResetSerializer, responses={202: None})
    def post(self, request):
        ser = PasswordResetSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        email = ser.validated_data["email"].lower()
        user = User.objects.filter(email__iexact=email, is_active=True, is_placeholder=False).first()
        if user and user.has_usable_password():
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = default_token_generator.make_token(user)
            link = f"{settings.SITE_URL}/#reset/{uid}/{token}"
            try:
                send_mail(
                    "SA7NI password reset",
                    "Someone asked to reset the password of your SA7NI account.\n\n"
                    f"Open this link within 3 hours to choose a new password:\n{link}\n\n"
                    "If it wasn't you, ignore this email.",
                    None, [user.email],
                )
            except Exception:  # never reveal mail failures (or whether the account exists)
                log.exception("Password reset email failed")
        # Always the same answer: no account enumeration.
        return Response(status=status.HTTP_202_ACCEPTED)


@anon_csrf
@sensitive
class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [IPScopedThrottle]
    throttle_scope = "password_reset"

    @extend_schema(request=PasswordResetConfirmSerializer, responses={204: None})
    def post(self, request):
        ser = PasswordResetConfirmSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        try:
            pk = force_str(urlsafe_base64_decode(data["uid"]))
            user = User.objects.get(pk=pk, is_active=True, is_placeholder=False)
        except (ValueError, TypeError, OverflowError, User.DoesNotExist):
            user = None
        if user is None or not default_token_generator.check_token(user, data["token"]):
            return Response(error_body("invalid_token", "This reset link is invalid or has expired."),
                            status=status.HTTP_400_BAD_REQUEST)
        password_validation.validate_password(data["new_password"], user)
        user.set_password(data["new_password"])
        user.save(update_fields=["password"])
        return Response(status=status.HTTP_204_NO_CONTENT)
