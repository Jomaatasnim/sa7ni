import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command

from conftest import image_bytes
from recipes.models import Recipe
from social.models import Favorite, Rating

pytestmark = pytest.mark.django_db
URL = "/api/v1/me/import/"


@pytest.fixture
def seeded(db):
    call_command("seed_recipes")


def test_import_maps_legacy_indexes(auth, user, seeded):
    data = {
        "base": 18,
        "recipes": [
            {"title": "Ma recette", "category": "Desserts", "prep_time": "—", "servings": "4 Personnes",
             "ingredients": ["Farine", ""], "steps": ["Mélanger."], "image": "image_0"},
            {"title": "Sans photo", "category": "Weird", "ingredients": [], "steps": []},
            {"title": "   ", "category": "Lunch"},
        ],
        "favorites": [0, 18, 19, 20, 999],
        "ratings": {"1": 5, "19": 3, "500": 4},
    }
    photo = SimpleUploadedFile("x.jpg", image_bytes(), content_type="image/jpeg")
    r = auth.post(URL, {"data": json.dumps(data), "image_0": photo}, format="multipart")
    assert r.status_code == 200, r.content
    assert r.json() == {"recipes": 2, "favorites": 3, "ratings": 2, "skipped": 1}
    mine = Recipe.objects.filter(author=user).order_by("created_at")
    assert [m.title for m in mine] == ["Ma recette", "Sans photo"]
    assert mine[0].image and mine[0].prep_time == "" and mine[0].ingredients == ["Farine"]
    assert mine[1].category == "Dinner"
    assert set(Favorite.objects.filter(user=user).values_list("recipe__title", flat=True)) == {
        "Kosksi bedjej", "Ma recette", "Sans photo"}
    cheesecake = Recipe.objects.get(seed_order=1)
    assert Rating.objects.get(user=user, recipe=cheesecake).value == 5
    assert cheesecake.rating_count == 38
    user.refresh_from_db()
    assert user.legacy_import_done
    # one-time only
    again = auth.post(URL, {"data": json.dumps(data)}, format="multipart")
    assert again.status_code == 409 and again.json()["error"]["code"] == "already_imported"


def test_old_base_12_indexes(auth, user, seeded):
    data = {"base": 12, "recipes": [{"title": "Old", "category": "Lunch"}], "favorites": [11, 12]}
    assert auth.post(URL, {"data": json.dumps(data)}, format="multipart").json()["favorites"] == 2
    titles = set(Favorite.objects.filter(user=user).values_list("recipe__title", flat=True))
    assert titles == {"Thé aux pignons", "Old"}


def test_bad_image_keeps_recipe(auth, user, seeded):
    data = {"recipes": [{"title": "Photo cassée", "category": "Lunch", "image": "image_0"}]}
    bad = SimpleUploadedFile("x.jpg", b"not an image", content_type="image/jpeg")
    r = auth.post(URL, {"data": json.dumps(data), "image_0": bad}, format="multipart")
    assert r.json()["recipes"] == 1 and not Recipe.objects.get(author=user).image


def test_decline_marks_done_and_validation(auth, user):
    assert auth.post(URL, {"data": "not json"}, format="multipart").status_code == 400
    assert auth.post(URL, {"data": json.dumps({"ratings": {"x": 3}})}, format="multipart").status_code == 400
    assert auth.post(URL, {"data": json.dumps({"recipes": [{}] * 51})}, format="multipart").status_code == 400
    r = auth.post(URL, {"data": "{}"}, format="multipart")
    assert r.json() == {"recipes": 0, "favorites": 0, "ratings": 0, "skipped": 0}
    user.refresh_from_db()
    assert user.legacy_import_done


def test_import_requires_auth(api):
    assert api.post(URL, {"data": "{}"}, format="multipart").status_code == 401
