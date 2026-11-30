import pytest

from conftest import client_for
from notifications.models import Notification
from recipes.models import Recipe
from social.models import Rating
from social.services import remove_rating, set_rating

pytestmark = pytest.mark.django_db


def url(r):
    return f"/api/v1/recipes/{r.pk}/rating/"


def test_rating_builds_on_seed_baseline_and_returns_to_it(auth, user, make_recipe):
    r = make_recipe(rating_sum=4.5 * 21, rating_count=21, rating_avg=4.5)
    d = auth.put(url(r), {"value": 1}).json()
    assert d == {"rating_avg": round((94.5 + 1) / 22, 1), "rating_count": 22, "my_rating": 1}
    d = auth.put(url(r), {"value": 5}).json()  # change: count unchanged
    assert d["rating_count"] == 22 and d["rating_avg"] == round((94.5 + 5) / 22, 1)
    d = auth.delete(url(r)).json()
    assert d == {"rating_avg": 4.5, "rating_count": 21, "my_rating": None}
    r.refresh_from_db()
    assert r.rating_sum == pytest.approx(94.5)
    assert Notification.objects.filter(user=user, type="rated").count() == 2


def test_aggregate_matches_ratings_table(make_recipe, make_user):
    r = make_recipe()
    users = [make_user() for _ in range(6)]
    for u, v in zip(users, [5, 4, 3, 5, 1, 2]):
        set_rating(u, r, v)
    set_rating(users[0], r, 2)      # change
    set_rating(users[1], r, 4)      # same value: no-op
    remove_rating(users[2], r)      # remove
    assert remove_rating(users[2], r) is None  # removing twice is harmless
    r.refresh_from_db()
    values = list(Rating.objects.filter(recipe=r).values_list("value", flat=True))
    assert r.rating_count == len(values) == 5
    assert r.rating_avg == pytest.approx(sum(values) / len(values))
    for u in users[1:]:
        remove_rating(u, r)
    remove_rating(users[0], r)
    r.refresh_from_db()
    assert (r.rating_count, r.rating_avg, r.rating_sum) == (0, 0, 0)


@pytest.mark.parametrize("value", [0, 6, "x", None])
def test_rating_value_validation(auth, make_recipe, value):
    r = make_recipe()
    assert auth.put(url(r), {"value": value}, format="json").status_code == 400


def test_rating_requires_auth(api, make_recipe):
    assert api.put(url(make_recipe()), {"value": 3}).status_code == 401


def test_my_rating_in_detail(make_recipe, user, other):
    r = make_recipe()
    client_for(user).put(url(r), {"value": 3})
    assert client_for(user).get(f"/api/v1/recipes/{r.pk}/").json()["my_rating"] == 3
    assert client_for(other).get(f"/api/v1/recipes/{r.pk}/").json()["my_rating"] is None


def test_set_rating_handles_concurrent_insert(make_recipe, user, monkeypatch):
    """Simulate the unique-constraint race: the row appears between our SELECT and INSERT."""
    r = make_recipe()
    Rating.objects.create(user=user, recipe=r, value=2)
    Recipe.objects.filter(pk=r.pk).update(rating_sum=2, rating_count=1, rating_avg=2)
    real_filter = Rating.objects.select_for_update

    class Empty:
        def filter(self, **kw):
            class Q:
                def first(self_inner):
                    return None
            return Q()

        def get(self, **kw):
            return real_filter().get(**kw)

    monkeypatch.setattr(Rating.objects, "select_for_update", lambda: Empty())
    assert set_rating(user, r, 4) == 2
    r.refresh_from_db()
    assert (r.rating_count, r.rating_avg) == (1, 4)
