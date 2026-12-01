import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import EmailMessage
from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from recipes.serializers import clean_text

from .models import SupportMessage

log = logging.getLogger(__name__)


class SupportInput(serializers.Serializer):
    message = serializers.CharField(max_length=5000)
    language = serializers.ChoiceField(choices=["en", "fr", "ar"], required=False)

    def validate_message(self, value):
        value = clean_text(value)
        if not value:
            raise serializers.ValidationError("Write your message first.", code="message_required")
        return value


def recipients():
    if settings.SUPPORT_EMAIL_TO:
        return list(settings.SUPPORT_EMAIL_TO)
    User = get_user_model()
    return list(User.objects.filter(is_active=True, is_placeholder=False)
                .filter(is_staff=True).values_list("email", flat=True)[:20])


def send_support_email(msg_id):
    msg = SupportMessage.objects.get(pk=msg_id)
    to = recipients()
    if not to:
        log.warning("Support message %s stored but no recipient configured", msg_id)
        return
    try:
        EmailMessage(
            subject=f"[SA7NI support] message #{msg.pk}",
            body=f"From: {msg.email}\nLanguage: {msg.language or '-'}\n\n{msg.message}",
            to=to, reply_to=[msg.email],
        ).send()
        SupportMessage.objects.filter(pk=msg.pk).update(emailed=True)
    except Exception:
        log.exception("Support email %s could not be sent (stored in DB)", msg_id)


class SupportView(APIView):
    """Help & Support form (replaces the old mailto: link). Stored, then emailed to admins."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "support"

    @extend_schema(request=SupportInput, responses={201: None})
    def post(self, request):
        ser = SupportInput(data=request.data)
        ser.is_valid(raise_exception=True)
        with transaction.atomic():
            msg = SupportMessage.objects.create(user=request.user, email=request.user.email,
                                                message=ser.validated_data["message"],
                                                language=ser.validated_data.get("language", ""))
            transaction.on_commit(lambda: send_support_email(msg.pk))
        return Response({"id": msg.pk}, status=status.HTTP_201_CREATED)
