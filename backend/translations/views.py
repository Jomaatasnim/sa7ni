from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .services import translate_many

LANGS = ["en", "fr", "ar"]
MAX_TEXTS = 80
MAX_TEXT = 2000
MAX_TOTAL = 30000


class TranslateInput(serializers.Serializer):
    source = serializers.ChoiceField(choices=[*LANGS, "auto"])
    target = serializers.ChoiceField(choices=LANGS)
    texts = serializers.ListField(child=serializers.CharField(max_length=MAX_TEXT, allow_blank=True,
                                                              trim_whitespace=False),
                                  min_length=1, max_length=MAX_TEXTS)

    def validate_texts(self, value):
        if sum(len(t) for t in value) > MAX_TOTAL:
            raise serializers.ValidationError("Too much text in one request.", code="too_long")
        return value


class TranslateView(APIView):
    """Server-side translation proxy (MyMemory by default) with chunking and a DB cache."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "translate"

    @extend_schema(request=TranslateInput, responses={200: inline_serializer("TranslateResult", {
        "translations": serializers.ListField(child=serializers.CharField(allow_null=True))})})
    def post(self, request):
        ser = TranslateInput(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        return Response({"translations": translate_many(d["texts"], d["source"], d["target"])})
