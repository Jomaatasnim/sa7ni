from django.db import transaction

MAX_PER_USER = 30


def recipe_payload(recipe, **extra):
    """Snapshot of what the front-end needs to render the message even after the recipe changes."""
    data = {"t": recipe.title, "id": str(recipe.pk)}
    if recipe.title_i18n:
        data["ti"] = recipe.title_i18n
    data.update(extra)
    return data


def notify(user, type_, **payload):
    """Create a notification and keep only the newest MAX_PER_USER (same cap as the old front-end)."""
    from .models import Notification

    if user is None or not user.is_active or getattr(user, "is_placeholder", False):
        return None
    with transaction.atomic():
        n = Notification.objects.create(user=user, type=type_, payload=payload)
        stale = list(
            Notification.objects.filter(user=user).order_by("-created_at", "-id")
            .values_list("id", flat=True)[MAX_PER_USER:MAX_PER_USER + 100]
        )
        if stale:
            Notification.objects.filter(id__in=stale).delete()
    return n
