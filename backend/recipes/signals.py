from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .cache import bump_recipes_version
from .models import Recipe


@receiver([post_save, post_delete], sender=Recipe)
def _recipe_changed(sender, **kwargs):
    # Covers Django-admin and shell edits too.
    bump_recipes_version()
