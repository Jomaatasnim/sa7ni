"""Rating aggregate maintenance.

The aggregate lives on Recipe (rating_sum, rating_count, rating_avg) and is changed with a single
UPDATE whose right-hand sides only reference the *old* row values (SQL semantics on PostgreSQL and
SQLite), inside the same transaction as the Rating row change. Concurrent raters therefore never
lose updates, and reads never recompute anything.
"""

from django.db import IntegrityError, transaction
from django.db.models import F, FloatField, Value
from django.db.models.functions import Cast, Coalesce, NullIf

from recipes.cache import bump_recipes_version
from recipes.models import Recipe

from .models import Rating


def _apply_delta(recipe_id, d_sum, d_count):
    new_sum = F("rating_sum") + Value(float(d_sum))
    new_count = Cast(F("rating_count") + Value(d_count), FloatField())
    Recipe.objects.filter(pk=recipe_id).update(
        rating_sum=new_sum,
        rating_count=F("rating_count") + Value(d_count),
        rating_avg=Coalesce(new_sum / NullIf(new_count, Value(0.0)), Value(0.0), output_field=FloatField()),
    )


def set_rating(user, recipe, value):
    """Create or change the user's rating. Returns the previous value (or None)."""
    previous = None
    with transaction.atomic():
        existing = Rating.objects.select_for_update().filter(user=user, recipe=recipe).first()
        if existing is None:
            try:
                with transaction.atomic():
                    Rating.objects.create(user=user, recipe=recipe, value=value)
            except IntegrityError:  # concurrent first rating by the same user: fall back to update
                existing = Rating.objects.select_for_update().get(user=user, recipe=recipe)
            else:
                _apply_delta(recipe.pk, value, 1)
        if existing is not None:
            previous = existing.value
            if previous != value:
                existing.value = value
                existing.save(update_fields=["value", "updated_at"])
                _apply_delta(recipe.pk, value - previous, 0)
    bump_recipes_version()
    return previous


def remove_rating(user, recipe):
    """Delete the user's rating. Returns the removed value (or None)."""
    with transaction.atomic():
        existing = Rating.objects.select_for_update().filter(user=user, recipe=recipe).first()
        if existing is None:
            return None
        value = existing.value
        existing.delete()
        _apply_delta(recipe.pk, -value, -1)
    bump_recipes_version()
    return value
