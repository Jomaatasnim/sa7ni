from django.conf import settings
from django.db import models


class Notification(models.Model):
    """Rendered by the front-end from `type` + `payload` in the reader's language (i18n key n.<type>)."""

    class Type(models.TextChoices):
        WELCOME = "welcome"
        PUBLISHED = "published"
        UPDATED = "updated"
        DELETED = "deleted"
        RATED = "rated"
        FAVORITED = "favorited"
        HIDDEN = "hidden"
        UNHIDDEN = "unhidden"
        IMPORTED = "imported"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    type = models.CharField(max_length=20, choices=Type.choices)
    payload = models.JSONField(default=dict, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["user", "-created_at"], name="notif_user_created_idx"),
                   models.Index(fields=["user", "is_read"], name="notif_user_unread_idx")]

    def __str__(self):
        return f"{self.user_id}:{self.type}"
