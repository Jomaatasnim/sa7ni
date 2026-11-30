import io

import pytest
from django.core.cache import cache
from PIL import Image
from rest_framework.test import APIClient

from accounts.models import User
from recipes.models import Recipe


@pytest.fixture(autouse=True)
def _isolation(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def make_user(db):
    counter = {"n": 0}

    def make(email=None, password="Sup3r-secret-pw", **extra):
        counter["n"] += 1
        email = email or f"user{counter['n']}@example.com"
        extra.setdefault("display_name", f"User {counter['n']}")
        return User.objects.create_user(email=email, password=password, **extra)

    return make


@pytest.fixture
def user(make_user):
    return make_user(email="alice@example.com", display_name="Alice")


@pytest.fixture
def other(make_user):
    return make_user(email="bob@example.com", display_name="Bob")


@pytest.fixture
def admin_user(make_user):
    return make_user(email="admin@example.com", display_name="Admin", is_staff=True)


@pytest.fixture
def auth(user):
    """A separate, logged-in client (the `api` fixture stays anonymous)."""
    c = APIClient()
    c.force_login(user)
    return c


def client_for(u):
    c = APIClient()
    c.force_login(u)
    return c


@pytest.fixture
def as_client():
    return client_for


@pytest.fixture
def make_recipe(db, make_user):
    def make(author=None, **kw):
        author = author or make_user()
        kw.setdefault("title", "Lablebi")
        kw.setdefault("category", "Lunch")
        kw.setdefault("ingredients", ["pois chiches", "cumin"])
        kw.setdefault("steps", ["Cuire.", "Servir."])
        return Recipe.objects.create(author=author, **kw)

    return make


def image_bytes(fmt="JPEG", size=(1600, 1200), color=(200, 100, 50), mode="RGB", exif=None):
    img = Image.new(mode, size, color)
    buf = io.BytesIO()
    kwargs = {}
    if exif is not None:
        kwargs["exif"] = exif
    img.save(buf, format=fmt, **kwargs)
    return buf.getvalue()


@pytest.fixture
def jpeg():
    return image_bytes


@pytest.fixture
def rates(monkeypatch):
    """Override DRF throttle rates for one test: rates(login="2/min")."""
    from rest_framework.throttling import SimpleRateThrottle

    def set_rates(**overrides):
        monkeypatch.setattr(SimpleRateThrottle, "THROTTLE_RATES", {**SimpleRateThrottle.THROTTLE_RATES, **overrides})

    return set_rates
