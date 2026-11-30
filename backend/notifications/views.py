from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.pagination import Pagination

from .models import Notification
from .serializers import NotificationSerializer


class NotificationPagination(Pagination):
    page_size = 30

    def get_paginated_response(self, data):
        resp = super().get_paginated_response(data)
        resp.data["unread_count"] = self.unread_count
        return resp


class NotificationListView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: NotificationSerializer(many=True)})
    def get(self, request):
        qs = Notification.objects.filter(user=request.user)
        paginator = NotificationPagination()
        paginator.unread_count = qs.filter(is_read=False).count()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response(NotificationSerializer(page, many=True).data)

    @extend_schema(responses={204: None})
    def delete(self, request):
        """Clear all."""
        Notification.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MarkAllReadView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
        return Response(status=status.HTTP_204_NO_CONTENT)
