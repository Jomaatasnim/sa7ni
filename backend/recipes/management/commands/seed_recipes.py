"""Seed the 18 original SA7NI recipes (from the old R/D arrays) with their photos, authors and
current ratings. Idempotent: recipes are matched on `seed_key`; use --update to overwrite them."""

import json
import re
import unicodedata
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from core.images import process_image
from recipes.models import Recipe

DATA_DIR = Path(__file__).resolve().parents[2] / "seed_data"


def slug(name):
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


class Command(BaseCommand):
    help = "Seed the original 18 recipes (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument("--update", action="store_true", help="Overwrite existing seeded recipes.")

    @transaction.atomic
    def handle(self, *args, update=False, **opts):
        User = get_user_model()
        items = json.loads((DATA_DIR / "recipes.json").read_text(encoding="utf-8"))
        created = updated = 0
        for item in items:
            author, _ = User.objects.get_or_create(
                email=f"{slug(item['author'])}@seed.sa7ni.invalid",
                defaults={"display_name": item["author"][:30], "is_active": False, "is_placeholder": True},
            )
            if author.has_usable_password():
                author.set_unusable_password()
                author.save(update_fields=["password"])
            recipe = Recipe.objects.filter(seed_key=item["seed_key"]).first()
            if recipe and not update:
                continue
            is_new = recipe is None
            recipe = recipe or Recipe(seed_key=item["seed_key"])
            recipe.seed_order = item["order"]
            recipe.title = item["title"]
            recipe.title_i18n = item["title_i18n"]
            recipe.author = author
            recipe.category = item["category"]
            recipe.prep_time = item["prep_time"]
            recipe.servings = item["servings"]
            recipe.ingredients = item["ingredients"]
            recipe.steps = item["steps"]
            if is_new:  # the seed baseline; real ratings are added on top atomically
                recipe.rating_count = item["rating_count"]
                recipe.rating_sum = round(item["rating_avg"] * item["rating_count"], 4)
                recipe.rating_avg = item["rating_avg"]
            img_path = DATA_DIR / "images" / item["image"]
            if img_path.is_file() and (is_new or update):
                with img_path.open("rb") as fh:
                    content = process_image(fh)
                if recipe.image:
                    recipe.image.delete(save=False)
                recipe.image.save(content.name, content, save=False)
            recipe.save()
            created += is_new
            updated += not is_new
        self.stdout.write(self.style.SUCCESS(f"Seed recipes: {created} created, {updated} updated."))
