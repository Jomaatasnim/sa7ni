import json
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command

from conftest import client_for, image_bytes
from notifications.models import Notification
from recipes.models import Recipe, detect_language

pytestmark = pytest.mark.django_db
LIST = "/api/v1/recipes/"


def detail(r):
    return f"/api/v1/recipes/{r.pk}/"


def multipart(**fields):
    data = {}
    for k, v in fields.items():
        data[k] = json.dumps(v) if isinstance(v, list) else v
    return data


# ---------------------------------------------------------------- listing / visibility
def test_list_is_public_and_excludes_hidden(api, make_recipe):
    make_recipe(title="Brik")
    make_recipe(title="Secret", is_hidden=True)
    r = api.get(LIST)
    assert r.status_code == 200
    titles = [x["title"] for x in r.json()["results"]]
    assert titles == ["Brik"]
    item = r.json()["results"][0]
    assert set(item) == {"id", "title", "title_i18n", "author", "category", "image", "rating_avg",
                         "rating_count", "is_hidden", "created_at"}
    assert set(item["author"]) == {"id", "name"}  # never the author's email


def test_list_filters_and_search(api, make_recipe, make_user):
    chef = make_user(display_name="Rania")
    make_recipe(title="Kosksi bedjej", category="Dinner", title_i18n={"en": "Chicken Couscous"}, author=chef)
    make_recipe(title="Bambalouni", category="Breakfast")
    assert [x["title"] for x in api.get(LIST, {"category": "Dinner"}).json()["results"]] == ["Kosksi bedjej"]
    assert api.get(LIST, {"category": "Nope"}).json()["count"] == 0
    assert api.get(LIST, {"search": "CHICKEN"}).json()["count"] == 1
    assert api.get(LIST, {"search": "rania"}).json()["count"] == 1
    assert api.get(LIST, {"search": "bamba", "category": "Dinner"}).json()["count"] == 0
    assert api.get(LIST, {"search": "x" * 500}).status_code == 200


def test_list_is_paginated_and_ordered_by_popularity(api, make_recipe):
    for i in range(30):
        make_recipe(title=f"R{i}", rating_avg=i % 5, rating_count=i)
    page1 = api.get(LIST).json()
    assert page1["count"] == 30 and len(page1["results"]) == 24 and page1["next"]
    avgs = [x["rating_avg"] for x in page1["results"]]
    assert avgs == sorted(avgs, reverse=True)
    page2 = api.get(LIST, {"page": 2}).json()
    assert len(page2["results"]) == 6
    assert api.get(LIST, {"page_size": 500}).json()["results"].__len__() == 30  # capped at 100
    assert api.get(LIST, {"page": 99}).status_code == 404


def test_hidden_detail_visible_only_to_owner_and_admin(api, make_recipe, user, other, admin_user):
    r = make_recipe(author=user, is_hidden=True)
    assert api.get(detail(r)).status_code == 404
    assert client_for(other).get(detail(r)).status_code == 404
    assert client_for(user).get(detail(r)).status_code == 200
    assert client_for(admin_user).get(detail(r)).status_code == 200


def test_detail_has_per_user_fields(auth, make_recipe, user, other):
    mine = make_recipe(author=user)
    theirs = make_recipe(author=other)
    d = auth.get(detail(mine)).json()
    assert d["can_edit"] is True and d["can_moderate"] is False and d["my_rating"] is None
    assert d["is_favorite"] is False and d["ingredients"] == ["pois chiches", "cumin"]
    assert d["content_lang"] == "auto"
    assert auth.get(detail(theirs)).json()["can_edit"] is False


def test_unknown_recipe_and_bad_id(api):
    assert api.get("/api/v1/recipes/00000000-0000-0000-0000-000000000000/").json()["error"]["code"] == "not_found"
    assert api.get("/api/v1/recipes/not-a-uuid/").status_code == 404


# ---------------------------------------------------------------- create / validation / uploads
def test_create_requires_auth(api):
    assert api.post(LIST, {"title": "x", "category": "Lunch"}).status_code == 401


def test_create_with_photo_multipart(auth, user, settings):
    photo = SimpleUploadedFile("evil.php.jpg", image_bytes(size=(3000, 2000)), content_type="image/jpeg")
    r = auth.post(LIST, multipart(title="  Ojja ", category="Lunch", prep_time="20 min", servings="2 Personnes",
                                  ingredients=["Merguez", " ", "Œufs"], steps=["Faire revenir.", "Servir."],
                                  image=photo), format="multipart")
    assert r.status_code == 201, r.content
    d = r.json()
    assert d["title"] == "Ojja" and d["author"]["name"] == "Alice" and d["ingredients"] == ["Merguez", "Œufs"]
    assert d["content_lang"] == "fr"
    assert d["image"].startswith("/media/recipes/") and d["image"].endswith(".jpg")
    assert "evil" not in d["image"]
    rec = Recipe.objects.get(pk=d["id"])
    from PIL import Image
    with Image.open(rec.image.path) as im:
        assert max(im.size) == 1000 and im.format == "JPEG"
    assert Notification.objects.filter(user=user, type="published").exists()


def test_create_json_body(auth):
    r = auth.post(LIST, {"title": "Tea", "category": "Drinks", "ingredients": ["Green tea"], "steps": []})
    assert r.status_code == 201 and r.json()["image"] is None


@pytest.mark.parametrize("payload,field,code", [
    ({"category": "Lunch"}, "title", "required"),
    ({"title": "   ", "category": "Lunch"}, "title", "blank"),
    ({"title": "x" * 101, "category": "Lunch"}, "title", "max_length"),
    ({"title": "Ok", "category": "Brunch"}, "category", "invalid_choice"),
    ({"title": "Ok", "category": "Lunch", "ingredients": ["a"] * 61}, "ingredients", "too_many"),
    ({"title": "Ok", "category": "Lunch", "ingredients": ["a" * 301]}, "ingredients", "item_too_long"),
    ({"title": "Ok", "category": "Lunch", "steps": "not json"}, "steps", "not_a_list"),
    ({"title": "Ok", "category": "Lunch", "steps": [1, 2]}, "steps", "not_a_list"),
    ({"title": "Ok", "category": "Lunch", "prep_time": "x" * 61}, "prep_time", "max_length"),
])
def test_create_validation(auth, payload, field, code):
    r = auth.post(LIST, payload)
    assert r.status_code == 400
    err = r.json()["error"]
    assert err["code"] == "validation_error"
    assert err["fields"][field][0]["code"] == code


@pytest.mark.parametrize("content,code", [
    (b"<?php system($_GET['c']); ?>", "image_invalid"),
    (b"<svg xmlns='http://www.w3.org/2000/svg' onload='alert(1)'/>", "image_invalid"),
    (b"", "empty"),
])
def test_upload_rejects_non_images(auth, content, code):
    f = SimpleUploadedFile("photo.jpg", content, content_type="image/jpeg")
    r = auth.post(LIST, multipart(title="x", category="Lunch", image=f), format="multipart")
    assert r.status_code == 400
    assert r.json()["error"]["fields"]["image"][0]["code"] == code


def test_upload_rejects_unsupported_format_and_size(auth, settings):
    bmp = SimpleUploadedFile("a.jpg", image_bytes(fmt="BMP", size=(10, 10)), content_type="image/jpeg")
    r = auth.post(LIST, multipart(title="x", category="Lunch", image=bmp), format="multipart")
    assert r.json()["error"]["fields"]["image"][0]["code"] == "image_type"
    settings.IMAGE_MAX_UPLOAD_BYTES = 1000
    big = SimpleUploadedFile("a.jpg", image_bytes(size=(800, 800)), content_type="image/jpeg")
    r = auth.post(LIST, multipart(title="x", category="Lunch", image=big), format="multipart")
    assert r.json()["error"]["fields"]["image"][0]["code"] == "image_too_large"


def test_upload_is_throttled(auth, rates):
    rates(upload="2/hour")
    codes = [auth.post(LIST, {"title": f"t{i}", "category": "Lunch"}).status_code for i in range(3)]
    assert codes == [201, 201, 429]


# ---------------------------------------------------------------- update / delete / permissions
def test_owner_can_update_and_replace_photo(auth, user):
    first = SimpleUploadedFile("a.jpg", image_bytes(), content_type="image/jpeg")
    rid = auth.post(LIST, multipart(title="A", category="Lunch", image=first), format="multipart").json()["id"]
    old_path = Path(Recipe.objects.get(pk=rid).image.path)
    second = SimpleUploadedFile("b.png", image_bytes(fmt="PNG", mode="RGBA", color=(0, 0, 0, 0)),
                                content_type="image/png")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("recipes.views.transaction.on_commit", lambda fn: fn())
        r = auth.patch(f"{LIST}{rid}/", multipart(title="B", steps=["one"], image=second), format="multipart")
    assert r.status_code == 200, r.content
    assert r.json()["title"] == "B" and r.json()["steps"] == ["one"] and r.json()["category"] == "Lunch"
    assert not old_path.exists()
    assert Notification.objects.filter(user=user, type="updated").count() == 1


def test_users_cannot_edit_or_delete_others_recipes(make_recipe, user, other):
    r = make_recipe(author=other, title="Bob's")
    c = client_for(user)
    assert c.patch(detail(r), {"title": "Mine now"}).status_code == 403
    assert c.put(detail(r), {"title": "Mine now", "category": "Lunch"}).status_code == 403
    assert c.delete(detail(r)).status_code == 403
    r.refresh_from_db()
    assert r.title == "Bob's"


def test_admin_can_edit_any_recipe_and_author_is_notified(make_recipe, other, admin_user):
    r = make_recipe(author=other, title="Kosksi bedjej", title_i18n={"en": "Chicken Couscous"})
    resp = client_for(admin_user).patch(detail(r), {"title": "Kosksi"})
    assert resp.status_code == 200
    r.refresh_from_db()
    assert r.title == "Kosksi" and r.title_i18n == {}  # edited title shown as typed
    assert Notification.objects.filter(user=other, type="updated", payload__by_admin=True).exists()


def test_role_admin_without_staff_flag_is_admin(make_recipe, make_user, other):
    mod = make_user(role="admin")
    r = make_recipe(author=other)
    assert client_for(mod).post(detail(r) + "hide/").status_code == 200


def test_owner_delete_removes_file(auth, user, monkeypatch):
    monkeypatch.setattr("recipes.views.transaction.on_commit", lambda fn: fn())
    f = SimpleUploadedFile("a.jpg", image_bytes(), content_type="image/jpeg")
    rid = auth.post(LIST, multipart(title="A", category="Lunch", image=f), format="multipart").json()["id"]
    path = Path(Recipe.objects.get(pk=rid).image.path)
    assert path.exists()
    assert auth.delete(f"{LIST}{rid}/").status_code == 204
    assert not path.exists() and not Recipe.objects.filter(pk=rid).exists()


def test_admin_can_delete_any(make_recipe, other, admin_user):
    r = make_recipe(author=other)
    assert client_for(admin_user).delete(detail(r)).status_code == 204
    assert Notification.objects.filter(user=other, type="deleted").exists()


# ---------------------------------------------------------------- moderation
def test_non_admin_cannot_hide_or_list_hidden(make_recipe, user, other):
    r = make_recipe(author=other)
    c = client_for(user)
    assert c.post(detail(r) + "hide/").status_code == 403
    assert c.post(detail(r) + "unhide/").status_code == 403
    make_recipe(is_hidden=True, title="H")
    assert all(not x["is_hidden"] for x in c.get(LIST, {"hidden": "only"}).json()["results"])
    # even the owner cannot un-hide their own recipe
    mine = make_recipe(author=user, is_hidden=True)
    assert c.post(detail(mine) + "unhide/").status_code == 403


def test_admin_hide_unhide_cycle(api, make_recipe, other, admin_user):
    r = make_recipe(author=other, title="Brik")
    a = client_for(admin_user)
    assert a.post(detail(r) + "hide/").json()["is_hidden"] is True
    assert api.get(LIST).json()["count"] == 0
    assert [x["title"] for x in a.get(LIST, {"hidden": "only"}).json()["results"]] == ["Brik"]
    assert Notification.objects.filter(user=other, type="hidden").exists()
    assert a.post(detail(r) + "hide/").status_code == 200  # idempotent
    assert a.post(detail(r) + "unhide/").json()["is_hidden"] is False
    assert api.get(LIST).json()["count"] == 1


# ---------------------------------------------------------------- my lists / stats
def test_my_recipes_favorites_and_stats(auth, user, other, make_recipe):
    mine = make_recipe(author=user, title="Mine")
    make_recipe(author=user, title="Mine hidden", is_hidden=True)
    fav = make_recipe(author=other, title="Fav")
    hidden_fav = make_recipe(author=other, title="Hidden fav")
    auth.put(detail(fav) + "favorite/")
    auth.put(detail(hidden_fav) + "favorite/")
    hidden_fav.is_hidden = True
    hidden_fav.save()
    auth.put(detail(mine) + "rating/", {"value": 4})
    assert [x["title"] for x in auth.get("/api/v1/me/recipes/").json()["results"]] == ["Mine hidden", "Mine"]
    assert [x["title"] for x in auth.get("/api/v1/me/favorites/").json()["results"]] == ["Fav"]
    assert auth.get("/api/v1/me/favorites/", {"search": "zzz"}).json()["count"] == 0
    assert auth.get("/api/v1/me/stats/").json() == {"recipes": 2, "saved": 1, "reviews": 1}


def test_favorite_toggle_is_idempotent(auth, user, make_recipe):
    r = make_recipe()
    assert auth.put(detail(r) + "favorite/").json() == {"is_favorite": True}
    assert auth.put(detail(r) + "favorite/").json() == {"is_favorite": True}
    assert Notification.objects.filter(user=user, type="favorited").count() == 1
    assert auth.get(detail(r)).json()["is_favorite"] is True
    assert auth.delete(detail(r) + "favorite/").json() == {"is_favorite": False}
    assert auth.delete(detail(r) + "favorite/").json() == {"is_favorite": False}


def test_cannot_rate_or_favorite_hidden_recipe(auth, make_recipe):
    r = make_recipe(is_hidden=True)
    assert auth.put(detail(r) + "rating/", {"value": 5}).status_code == 404
    assert auth.put(detail(r) + "favorite/").status_code == 404


# ---------------------------------------------------------------- performance
@pytest.mark.parametrize("path", [LIST, "/api/v1/me/favorites/", "/api/v1/me/recipes/"])
def test_list_query_count_is_constant(path, auth, user, make_recipe, make_user, django_assert_num_queries):
    from django.core.cache import cache

    def build(n):
        for _ in range(n):
            r = make_recipe(author=user if "me/recipes" in path else make_user())
            auth.put(detail(r) + "favorite/")

    build(3)
    cache.clear()
    with django_assert_num_queries(4):  # session + user + count + page (author via JOIN)
        assert auth.get(path).status_code == 200
    build(20)
    cache.clear()
    with django_assert_num_queries(4):
        assert len(auth.get(path).json()["results"]) == 23


def test_public_list_served_from_cache_and_invalidated(auth, make_recipe, django_assert_num_queries):
    from rest_framework.test import APIClient

    api = APIClient()  # anonymous
    make_recipe(title="One")
    api.get(LIST)
    with django_assert_num_queries(0):
        assert api.get(LIST).json()["count"] == 1
    auth.post(LIST, {"title": "Two", "category": "Lunch"})
    assert api.get(LIST).json()["count"] == 2


def test_etag_conditional_get(api, make_recipe):
    make_recipe()
    first = api.get(LIST)
    etag = first.headers["ETag"]
    assert "private" in first.headers["Cache-Control"] and "no-cache" in first.headers["Cache-Control"]
    assert api.get(LIST, HTTP_IF_NONE_MATCH=etag).status_code == 304


# ---------------------------------------------------------------- seed / misc
def test_seed_command_is_idempotent_and_keeps_ratings(db, settings):
    call_command("seed_recipes")
    call_command("seed_recipes")
    assert Recipe.objects.count() == 18
    kosksi = Recipe.objects.get(seed_key="kosksi-bedjej")
    assert kosksi.rating_avg == 4.5 and kosksi.rating_count == 21 and kosksi.image
    assert kosksi.title_i18n["ar"] == "كسكسي بالدجاج" and kosksi.seed_order == 0
    assert kosksi.author.is_placeholder and not kosksi.author.is_active
    assert not kosksi.author.has_usable_password()
    assert Recipe.objects.get(seed_key="kosksi-bel7am").content_lang == "ar"
    call_command("seed_recipes", "--update")
    assert Recipe.objects.count() == 18


def test_detect_language():
    assert detect_language(["Add the salt and mix"]) == "en"
    assert detect_language(["Ajouter le sel dans la marmite"]) == "fr"
    assert detect_language(["ملح"]) == "ar"
    assert detect_language(["Eggs"]) == "auto"
