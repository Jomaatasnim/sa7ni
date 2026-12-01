import io

import pytest
from django.test import RequestFactory, override_settings
from PIL import Image

from conftest import image_bytes
from core.images import ImageRejected, process_image
from core.net import client_ip

pytestmark = pytest.mark.django_db


def test_security_headers_on_api(api):
    r = api.get("/api/v1/config/")
    assert r.status_code == 200
    csp = r.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "script-src 'self'" in csp
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert r.headers["Cross-Origin-Opener-Policy"] == "same-origin"
    body = r.json()
    assert body["debug"] is False and "Lunch" in body["categories"]


def test_unknown_api_route_is_json_404(client):
    r = client.get("/api/v1/does-not-exist/")
    assert r.status_code == 404 and r.json() == {"error": {"code": "not_found", "message": "Not found."}}


def test_error_handlers_are_json(rf):
    from core import errors
    for fn, code in [(errors.handler400, 400), (errors.handler403, 403), (errors.handler500, 500),
                     (errors.csrf_failure, 403)]:
        resp = fn(rf.get("/")) if fn is not errors.handler500 else fn(rf.get("/"))
        assert resp.status_code == code and b'"error"' in resp.content


def test_unhandled_exception_is_generic_500(auth, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("secret internals /etc/passwd")
    monkeypatch.setattr("recipes.views.MyStatsView.get", boom)
    r = auth.get("/api/v1/me/stats/")
    assert r.status_code == 500
    assert r.json() == {"error": {"code": "server_error", "message": "Internal server error."}}


def test_healthz(client):
    assert client.get("/healthz").json() == {"status": "ok"}


def test_api_docs_restricted_to_admins(api, auth, admin_user):
    from conftest import client_for
    assert api.get("/api/v1/schema/").status_code == 401
    assert auth.get("/api/v1/schema/").status_code == 403
    r = client_for(admin_user).get("/api/v1/schema/")
    assert r.status_code == 200 and b"/api/v1/recipes/" in r.content


def test_client_ip_trusts_xff_only_behind_proxies(settings):
    rf = RequestFactory()
    req = rf.get("/", REMOTE_ADDR="10.0.0.2", HTTP_X_FORWARDED_FOR="6.6.6.6, 1.2.3.4")
    settings.NUM_PROXIES = 0
    assert client_ip(req) == "10.0.0.2"
    settings.NUM_PROXIES = 1
    assert client_ip(req) == "1.2.3.4"
    settings.NUM_PROXIES = 5
    assert client_ip(req) == "6.6.6.6"
    assert client_ip(rf.get("/", REMOTE_ADDR="10.0.0.3")) == "10.0.0.3"


def test_process_image_strips_exif_and_resizes():
    exif = Image.Exif()
    exif[0x010F] = "SpyCam"          # Make
    exif[0x0112] = 6                 # Orientation: rotate 90
    data = image_bytes(size=(2000, 1000), exif=exif.tobytes())
    out = process_image(io.BytesIO(data))
    assert out.name.endswith(".jpg") and len(out.name) == 36
    with Image.open(io.BytesIO(out.read())) as im:
        assert im.format == "JPEG" and im.size == (500, 1000)  # orientation applied, then fit to 1000
        assert not im.getexif() and "exif" not in im.info


def test_process_image_flattens_transparency_and_gif():
    out = process_image(io.BytesIO(image_bytes(fmt="PNG", mode="RGBA", size=(10, 10), color=(0, 0, 0, 0))))
    with Image.open(io.BytesIO(out.read())) as im:
        assert im.getpixel((5, 5)) == (255, 255, 255)
    gif = io.BytesIO()
    Image.new("P", (20, 20)).save(gif, format="GIF")
    assert process_image(gif).name.endswith(".jpg")


@override_settings(IMAGE_MAX_PIXELS=1000)
def test_decompression_bomb_guard():
    with pytest.raises(ImageRejected) as exc:
        process_image(io.BytesIO(image_bytes(size=(100, 100))))
    assert exc.value.code in ("image_too_large", "image_invalid")


def test_truncated_image_is_rejected():
    data = image_bytes(size=(400, 400))[:300]
    with pytest.raises(ImageRejected):
        process_image(io.BytesIO(data))


def test_size_limit_without_size_attribute(settings):
    settings.IMAGE_MAX_UPLOAD_BYTES = 100
    with pytest.raises(ImageRejected) as exc:
        process_image(io.BytesIO(image_bytes(size=(200, 200))))
    assert exc.value.code == "image_too_large"


def test_prod_settings_refuse_unsafe_config(monkeypatch):
    import importlib
    import sys

    from django.core.exceptions import ImproperlyConfigured

    def load(**env):
        for k in ("DJANGO_DEBUG", "DJANGO_ALLOWED_HOSTS", "DJANGO_SECRET_KEY"):
            monkeypatch.delenv(k, raising=False)
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        monkeypatch.setenv("DATABASE_URL", "sqlite:///x")
        for mod in ("config.settings.prod", "config.settings.base"):
            sys.modules.pop(mod, None)
        return importlib.import_module("config.settings.prod")

    good_key = "k" * 60
    with pytest.raises(ImproperlyConfigured):
        load(DJANGO_DEBUG="true", DJANGO_ALLOWED_HOSTS="a.com", DJANGO_SECRET_KEY=good_key)
    with pytest.raises(ImproperlyConfigured):
        load(DJANGO_SECRET_KEY=good_key)
    with pytest.raises(ImproperlyConfigured):
        load(DJANGO_ALLOWED_HOSTS="a.com", DJANGO_SECRET_KEY="short")
    prod = load(DJANGO_ALLOWED_HOSTS="a.com", DJANGO_SECRET_KEY=good_key)
    assert prod.SESSION_COOKIE_SECURE and prod.SECURE_SSL_REDIRECT and prod.SECURE_HSTS_SECONDS >= 31536000
    for mod in ("config.settings.prod", "config.settings.base"):
        sys.modules.pop(mod, None)
