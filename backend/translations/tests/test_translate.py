import json
from urllib.parse import parse_qs, urlparse

import pytest

from translations.models import Translation
from translations.providers import EchoProvider, chunks

pytestmark = pytest.mark.django_db
URL = "/api/v1/translate/"


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def read(self, n=-1):
        return json.dumps(self.payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def provider(monkeypatch):
    calls = []

    def fake_urlopen(req, timeout=None):
        q = parse_qs(urlparse(req.full_url).query)
        calls.append(q)
        text = q["q"][0]
        if "FAIL" in text:
            return FakeResponse({"responseStatus": 403, "responseData": {"translatedText": "MYMEMORY WARNING: quota"}})
        if "SAME" in text:
            return FakeResponse({"responseStatus": 200, "responseData": {
                "translatedText": "PLEASE SELECT TWO DISTINCT LANGUAGES"}})
        return FakeResponse({"responseStatus": 200, "responseData": {"translatedText": "T&amp;" + text.upper()}})

    monkeypatch.setattr("translations.providers.urllib.request.urlopen", fake_urlopen)
    return calls


def test_translate_batch_uses_and_fills_cache(auth, provider):
    body = {"source": "fr", "target": "en", "texts": ["sel", "huile", "sel"]}
    d = auth.post(URL, body).json()
    assert d["translations"] == ["T&SEL", "T&HUILE", "T&SEL"]
    assert len(provider) == 2  # duplicates translated once
    assert provider[0]["langpair"] == ["fr|en"] and provider[0]["de"] == ["provider@example.com"]
    assert Translation.objects.count() == 2
    # second time: served from cache, no provider call, provider email never in the response
    r = auth.post(URL, body)
    assert len(provider) == 2 and "provider@example.com" not in r.content.decode()
    from django.core.cache import cache
    cache.clear()
    assert auth.post(URL, body).json()["translations"][1] == "T&HUILE"  # from DB cache
    assert len(provider) == 2


def test_failures_return_null_and_are_not_cached(auth, provider):
    d = auth.post(URL, {"source": "auto", "target": "ar", "texts": ["FAIL me", "ok", "SAME", "  "]}).json()
    assert d["translations"] == [None, "T&OK", "SAME", "  "]
    assert provider[0]["langpair"] == ["Autodetect|ar"]
    assert not Translation.objects.filter(source_text="FAIL me").exists()


def test_same_language_passthrough(auth, provider):
    assert auth.post(URL, {"source": "en", "target": "en", "texts": ["hi"]}).json()["translations"] == ["hi"]
    assert provider == []


def test_long_text_is_chunked(auth, provider):
    text = ("Mélanger la farine et le sucre. " * 40).strip()
    auth.post(URL, {"source": "fr", "target": "en", "texts": [text]})
    assert len(provider) > 1
    assert all(len(c["q"][0].encode()) <= 450 for c in provider)


def test_chunker_matches_frontend_rules():
    assert chunks("Short.") == ["Short."]
    arabic = "نقطع اللحم ونقوم بتبليله، " * 40
    parts = chunks(arabic)
    assert all(len(p.encode()) <= 450 for p in parts) and "".join(parts) == arabic
    no_space = "x" * 1000
    parts = chunks(no_space)
    assert "".join(parts) == no_space and all(len(p) <= 450 for p in parts)


def test_network_error_is_null(auth, monkeypatch):
    import urllib.error

    def boom(*a, **k):
        raise urllib.error.URLError("down")
    monkeypatch.setattr("translations.providers.urllib.request.urlopen", boom)
    assert auth.post(URL, {"source": "fr", "target": "en", "texts": ["x"]}).json()["translations"] == [None]


@pytest.mark.parametrize("body", [
    {"source": "de", "target": "en", "texts": ["x"]},
    {"source": "fr", "target": "auto", "texts": ["x"]},
    {"source": "fr", "target": "en", "texts": []},
    {"source": "fr", "target": "en", "texts": ["x"] * 81},
    {"source": "fr", "target": "en", "texts": ["x" * 2001]},
    {"source": "fr", "target": "en", "texts": ["x" * 2000] * 16},
])
def test_validation(auth, body):
    assert auth.post(URL, body).status_code == 400


def test_requires_auth_and_is_throttled(auth, provider, rates):
    from rest_framework.test import APIClient
    assert APIClient().post(URL, {"source": "fr", "target": "en", "texts": ["x"]}).status_code == 401
    rates(translate="2/min")
    codes = [auth.post(URL, {"source": "fr", "target": "en", "texts": ["x"]}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_other_providers(auth, settings):
    settings.TRANSLATION_PROVIDER = "echo"
    assert auth.post(URL, {"source": "fr", "target": "ar", "texts": ["sel"]}).json()["translations"] == ["[ar] sel"]
    settings.TRANSLATION_PROVIDER = "none"
    assert auth.post(URL, {"source": "fr", "target": "en", "texts": ["sel2"]}).json()["translations"] == [None]
    assert EchoProvider().translate("a", "fr", "en") == "[en] a"


def test_provider_key_is_sent_server_side(auth, provider, settings):
    settings.MYMEMORY_KEY = "secret-key"
    auth.post(URL, {"source": "fr", "target": "en", "texts": ["clé"]})
    assert provider[0]["key"] == ["secret-key"]


def test_provider_url_must_be_https(auth, provider, settings):
    settings.MYMEMORY_URL = "file:///etc/passwd"
    assert auth.post(URL, {"source": "fr", "target": "en", "texts": ["z"]}).json()["translations"] == [None]
    assert provider == []
