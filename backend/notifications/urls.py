from django.urls import path

from . import views

urlpatterns = [
    path("", views.NotificationListView.as_view(), name="notifications"),
    path("mark-all-read/", views.MarkAllReadView.as_view(), name="notifications-mark-all-read"),
]
