import pytest
from django.core import mail

from support.models import SupportMessage

pytestmark = pytest.mark.django_db
URL = "/api/v1/support/"


def test_message_is_stored_and_emailed(auth, user, settings, django_capture_on_commit_callbacks):
    settings.SUPPORT_EMAIL_TO = ["help@sa7ni.example"]
    with django_capture_on_commit_callbacks(execute=True):
        r = auth.post(URL, {"message": "  The photo upload fails\x07 ", "language": "fr"})
    assert r.status_code == 201
    msg = SupportMessage.objects.get()
    assert msg.message == "The photo upload fails" and msg.email == user.email and msg.emailed
    assert mail.outbox[0].to == ["help@sa7ni.example"] and mail.outbox[0].reply_to == [user.email]


def test_falls_back_to_staff_recipients(auth, admin_user, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        auth.post(URL, {"message": "hello"})
    assert mail.outbox[0].to == [admin_user.email]


def test_no_recipient_or_mail_failure_keeps_message(auth, monkeypatch, admin_user, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        monkeypatch.setattr("support.views.recipients", lambda: [])
        assert auth.post(URL, {"message": "one"}).status_code == 201
    monkeypatch.undo()

    def boom(self, *a, **k):
        raise OSError("smtp down")
    monkeypatch.setattr("support.views.EmailMessage.send", boom)
    with django_capture_on_commit_callbacks(execute=True):
        assert auth.post(URL, {"message": "two"}).status_code == 201
    assert SupportMessage.objects.filter(emailed=False).count() == 2


@pytest.mark.parametrize("body", [{"message": "   "}, {"message": "x" * 5001}, {}, {"message": "x", "language": "de"}])
def test_validation(auth, body):
    assert auth.post(URL, body).status_code == 400


def test_requires_auth_and_throttled(auth, rates):
    from rest_framework.test import APIClient
    assert APIClient().post(URL, {"message": "x"}).status_code == 401
    rates(support="1/hour")
    assert [auth.post(URL, {"message": "x"}).status_code for _ in range(2)] == [201, 429]
