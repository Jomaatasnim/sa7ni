import re

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework.fields import get_error_detail

from .models import User


def check_password_strength(password, user, field="password"):
    try:
        password_validation.validate_password(password, user)
    except DjangoValidationError as exc:
        raise serializers.ValidationError({field: get_error_detail(exc)}) from None


NAME_RE = re.compile(r"[<>&\"\x00-\x1f]")


def clean_name(value: str) -> str:
    value = NAME_RE.sub("", value or "").strip()
    return re.sub(r"\s+", " ", value)


class UserSerializer(serializers.ModelSerializer):
    is_admin = serializers.BooleanField(read_only=True)

    class Meta:
        model = User
        fields = ["id", "email", "display_name", "role", "is_admin", "date_joined", "legacy_import_done"]
        read_only_fields = fields


class RegisterSerializer(serializers.Serializer):
    display_name = serializers.CharField(max_length=30, trim_whitespace=True)
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(max_length=128, write_only=True, trim_whitespace=False)

    def validate_display_name(self, value):
        value = clean_name(value)
        if not value:
            raise serializers.ValidationError("Enter your name.", code="name_required")
        return value

    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("This email already has an account.", code="email_exists")
        return value

    def validate(self, attrs):
        user = User(email=attrs["email"], display_name=attrs["display_name"])
        check_password_strength(attrs["password"], user)
        return attrs

    def create(self, validated):
        return User.objects.create_user(
            email=validated["email"], password=validated["password"], display_name=validated["display_name"]
        )


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(max_length=128, trim_whitespace=False)


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(max_length=128, trim_whitespace=False)
    new_password = serializers.CharField(max_length=128, trim_whitespace=False)

    def validate_current_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("Current password is incorrect.", code="wrong_password")
        return value

    def validate(self, attrs):
        check_password_strength(attrs["new_password"], self.context["request"].user, "new_password")
        return attrs


class PasswordResetSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField(max_length=64)
    token = serializers.CharField(max_length=128)
    new_password = serializers.CharField(max_length=128, trim_whitespace=False)
