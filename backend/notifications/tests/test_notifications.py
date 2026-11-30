import pytest

from conftest import client_for
from notifications.models import Notification
from notifications.services import MAX_PER_USER, notify

pytestmark = pytest.mark.django_db
URL = "/api/v1/notifications/"


def test_list_mark_read_clear(auth, user, other):
    notify(user, "welcome", name="Alice")
    notify(user, "rated", t="Brik", n=5)
    notify(other, "welcome", name="Bob")
    d = auth.get(URL).json()
    assert d["count"] == 2 and d["unread_count"] == 2
    assert d["results"][0]["type"] == "rated" and d["results"][0]["payload"] == {"t": "Brik", "n": 5}
    assert auth.post(URL + "mark-all-read/").status_code == 204
    assert auth.get(URL).json()["unread_count"] == 0
    assert auth.delete(URL).status_code == 204
    assert auth.get(URL).json()["count"] == 0
    assert client_for(other).get(URL).json()["count"] == 1  # other users untouched


def test_capped_per_user(user):
    for i in range(MAX_PER_USER + 7):
        notify(user, "rated", n=i)
    assert Notification.objects.filter(user=user).count() == MAX_PER_USER
    newest = Notification.objects.filter(user=user).first()
    assert newest.payload["n"] == MAX_PER_USER + 6


def test_no_notifications_for_placeholders_or_none(make_user):
    seed = make_user(is_active=False, is_placeholder=True)
    assert notify(seed, "welcome") is None and notify(None, "welcome") is None


def test_requires_auth(api):
    assert api.get(URL).status_code == 401


def test_query_count_constant(auth, user, django_assert_num_queries):
    for _ in range(25):
        notify(user, "welcome")
    with django_assert_num_queries(5):  # session, user, unread count, count, page
        auth.get(URL)
