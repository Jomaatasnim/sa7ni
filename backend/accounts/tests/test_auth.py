import re

import pytest
from django.core import mail
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.models import User
from notifications.models import Notification

pytestmark = pytest.mark.django_db

REGISTER = "/api/v1/auth/register/"
LOGIN = "/api/v1/auth/login/"
LOGOUT = "/api/v1/auth/logout/"
ME = "/api/v1/auth/me/"
CSRF = "/api/v1/auth/csrf/"
PW_CHANGE = "/api/v1/auth/password/change/"
PW_RESET = "/api/v1/auth/password/reset/"
PW_RESET_CONFIRM = "/api/v1/auth/password/reset/confirm/"
GOOD_PW = "Sup3r-secret-pw"


def csrf_client():
    c = APIClient(enforce_csrf_checks=True)
    token = c.get(CSRF).json()["csrf_token"]
    c.credentials(HTTP_X_CSRFTOKEN=token)
    return c


def test_register_logs_in_and_welcomes():
    c = csrf_client()
    r = c.post(REGISTER, {"display_name": " Tasnim <b> ", "email": "Tasnim@Example.com", "password": GOOD_PW})
    assert r.status_code == 201, r.content
    body = r.json()
    assert body["email"] == "tasnim@example.com"
    assert body["display_name"] == "Tasnim b"
    assert body["is_admin"] is False
    assert "password" not in body
    assert c.get(ME).status_code == 200
    user = User.objects.get(email="tasnim@example.com")
    assert Notification.objects.filter(user=user, type="welcome").exists()
    assert not user.password.startswith(GOOD_PW)


def test_register_duplicate_email_is_case_insensitive(user):
    c = csrf_client()
    r = c.post(REGISTER, {"display_name": "X", "email": "ALICE@example.com", "password": GOOD_PW})
    assert r.status_code == 400
    assert r.json()["error"]["fields"]["email"][0]["code"] == "email_exists"


@pytest.mark.parametrize("pw", ["short", "12345678901", "password123", "alice@example.com"])
def test_register_rejects_weak_passwords(pw):
    c = csrf_client()
    r = c.post(REGISTER, {"display_name": "Alice", "email": "alice@example.com", "password": pw})
    assert r.status_code == 400
    assert r.json()["error"]["fields"]["password"]


def test_register_rejects_empty_name_and_bad_email():
    c = csrf_client()
    r = c.post(REGISTER, {"display_name": "<>", "email": "nope", "password": GOOD_PW})
    fields = r.json()["error"]["fields"]
    assert r.status_code == 400 and "email" in fields and fields["display_name"][0]["code"] == "name_required"


def test_login_requires_csrf_token(user):
    c = APIClient(enforce_csrf_checks=True)
    r = c.post(LOGIN, {"email": user.email, "password": GOOD_PW})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "csrf_failed"


def test_login_success_sets_httponly_session_cookie(user):
    c = csrf_client()
    r = c.post(LOGIN, {"email": "ALICE@example.com", "password": GOOD_PW})
    assert r.status_code == 200
    assert r.json()["email"] == user.email
    cookie = r.cookies["sa7ni_session"]
    assert cookie["httponly"] and cookie["samesite"] == "Lax" and cookie["secure"]
    assert c.get(ME).json()["display_name"] == "Alice"


def test_login_wrong_password_is_generic(user):
    c = csrf_client()
    r1 = c.post(LOGIN, {"email": user.email, "password": "wrong-password"})
    r2 = c.post(LOGIN, {"email": "nobody@example.com", "password": "wrong-password"})
    assert r1.status_code == r2.status_code == 400
    assert r1.json() == r2.json()
    assert r1.json()["error"]["code"] == "invalid_credentials"


def test_inactive_and_placeholder_users_cannot_login(make_user):
    make_user(email="seed@seed.sa7ni.invalid", is_active=False, is_placeholder=True)
    c = csrf_client()
    assert c.post(LOGIN, {"email": "seed@seed.sa7ni.invalid", "password": GOOD_PW}).status_code == 400


def test_axes_locks_out_after_repeated_failures(user, settings):
    settings.AXES_FAILURE_LIMIT = 3
    c = csrf_client()
    for _ in range(3):
        c.post(LOGIN, {"email": user.email, "password": "bad-password"})
    r = c.post(LOGIN, {"email": user.email, "password": GOOD_PW})
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "locked_out"


def test_login_is_throttled(user, rates):
    rates(login="2/min")
    c = csrf_client()
    codes = [c.post(LOGIN, {"email": user.email, "password": "x" * 9}).status_code for _ in range(3)]
    assert codes == [400, 400, 429]
    err = c.post(LOGIN, {"email": user.email, "password": "x"}).json()["error"]
    assert err["code"] == "throttled" and err["retry_after"] > 0


def test_register_is_throttled_per_ip(rates):
    rates(register="1/hour")
    c = csrf_client()
    assert c.post(REGISTER, {"display_name": "A", "email": "a1@example.com", "password": GOOD_PW}).status_code == 201
    c2 = csrf_client()
    assert c2.post(REGISTER, {"display_name": "B", "email": "b1@example.com", "password": GOOD_PW}).status_code == 429


def test_logout_then_me_is_401(auth):
    assert auth.post(LOGOUT).status_code == 204
    r = auth.get(ME)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "not_authenticated"


def test_me_requires_auth(api):
    assert api.get(ME).status_code == 401


def test_change_password(auth, user):
    r = auth.post(PW_CHANGE, {"current_password": "nope", "new_password": "An0ther-long-pass"})
    assert r.status_code == 400
    assert r.json()["error"]["fields"]["current_password"][0]["code"] == "wrong_password"
    r = auth.post(PW_CHANGE, {"current_password": GOOD_PW, "new_password": "An0ther-long-pass"})
    assert r.status_code == 204
    assert auth.get(ME).status_code == 200  # session kept
    user.refresh_from_db()
    assert user.check_password("An0ther-long-pass")


def test_password_reset_flow(user):
    c = csrf_client()
    assert c.post(PW_RESET, {"email": "unknown@example.com"}).status_code == 202
    assert len(mail.outbox) == 0
    assert c.post(PW_RESET, {"email": "ALICE@example.com"}).status_code == 202
    assert len(mail.outbox) == 1
    m = re.search(r"#reset/([^/\s]+)/(\S+)", mail.outbox[0].body)
    uid, token = m.group(1), m.group(2)

    bad = c.post(PW_RESET_CONFIRM, {"uid": uid, "token": "bad-token", "new_password": "Brand-new-pass-1"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_token"
    weak = c.post(PW_RESET_CONFIRM, {"uid": uid, "token": token, "new_password": "123"})
    assert weak.status_code == 400
    ok = c.post(PW_RESET_CONFIRM, {"uid": uid, "token": token, "new_password": "Brand-new-pass-1"})
    assert ok.status_code == 204
    # token is single use (password hash changed)
    again = c.post(PW_RESET_CONFIRM, {"uid": uid, "token": token, "new_password": "Brand-new-pass-2"})
    assert again.status_code == 400
    assert c.post(LOGIN, {"email": user.email, "password": "Brand-new-pass-1"}).status_code == 200


def test_password_reset_bad_uid(db):
    c = csrf_client()
    r = c.post(PW_RESET_CONFIRM, {"uid": "!!!", "token": "x", "new_password": "Brand-new-pass-1"})
    assert r.status_code == 400


def test_password_reset_mail_failure_is_silent(user, monkeypatch):
    def boom(*a, **k):
        raise OSError("smtp down")
    monkeypatch.setattr("accounts.views.send_mail", boom)
    assert csrf_client().post(PW_RESET, {"email": user.email}).status_code == 202


def test_argon2_is_the_production_hasher():
    from config.settings import base
    assert base.PASSWORD_HASHERS[0].endswith("Argon2PasswordHasher")


def test_argon2_hash_roundtrip(settings, make_user):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.Argon2PasswordHasher"]
    u = make_user(email="argon@example.com")
    assert u.password.startswith("argon2")


def test_manager_helpers(db):
    su = User.objects.create_superuser("Root@Example.com", "Very-long-pass-1")
    assert su.is_admin and su.role == "admin" and su.email == "root@example.com"
    assert User.objects.get_by_natural_key("ROOT@example.com") == su
    nopw = User.objects.create_user("nopw@example.com", None, display_name="N")
    assert not nopw.has_usable_password() and str(nopw) == "N"
    with pytest.raises(ValueError):
        User.objects.create_user("", "x")


def test_reverse_names():
    assert reverse("auth-login") == LOGIN


def test_set_role_command(user):
    from django.core.management import CommandError, call_command
    call_command("set_role", "ALICE@example.com", "admin", "--staff")
    user.refresh_from_db()
    assert user.is_admin and user.is_staff
    call_command("set_role", "alice@example.com", "member")
    user.refresh_from_db()
    assert not user.is_admin and not user.is_staff
    with pytest.raises(CommandError):
        call_command("set_role", "nobody@example.com", "admin")
