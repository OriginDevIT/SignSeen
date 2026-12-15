"""Signup Terms and Privacy acknowledgment (#439).

No self-service account - email/password or Google - is created
without an explicit acknowledgment, and the accepted Terms and
Privacy versions plus the timestamp are stored on the account.
"""

import pytest
from rest_framework.test import APIClient

from .legal_versions import PRIVACY_VERSION, TERMS_VERSION
from .models import Account

SIGNUP = "/api/auth/signup/"
GOOGLE = "/api/auth/google/"
BODY = {"email": "new@example.com", "password": "longpassword1"}


def _stub_google(monkeypatch, email="g@example.com", name="G User"):
    monkeypatch.setattr(
        "apps.accounts.views.verify_google_id_token",
        lambda token: {"email": email, "name": name},
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "extra",
    [{}, {"terms_privacy_acknowledged": False},
     {"terms_privacy_acknowledged": "true"}],
)
def test_signup_without_acknowledgment_creates_no_account(extra):
    response = APIClient().post(SIGNUP, {**BODY, **extra}, format="json")
    assert response.status_code == 400
    assert "acknowledge" in response.json()["error"]
    assert not Account.objects.filter(email=BODY["email"]).exists()


@pytest.mark.django_db
def test_signup_with_acknowledgment_stores_versions_and_timestamp():
    response = APIClient().post(
        SIGNUP, {**BODY, "terms_privacy_acknowledged": True}, format="json"
    )
    assert response.status_code == 201
    account = Account.objects.get(email=BODY["email"])
    assert account.terms_accepted_version == TERMS_VERSION
    assert account.privacy_accepted_version == PRIVACY_VERSION
    assert account.terms_privacy_accepted_at is not None
    payload = response.json()["account"]
    assert payload["terms_accepted_version"] == TERMS_VERSION
    assert payload["privacy_accepted_version"] == PRIVACY_VERSION
    assert payload["terms_privacy_accepted_at"]


@pytest.mark.django_db
def test_google_new_account_without_acknowledgment_is_refused(
    settings, monkeypatch
):
    settings.GOOGLE_OAUTH_CLIENT_ID = "client-123"
    _stub_google(monkeypatch)
    response = APIClient().post(
        GOOGLE, {"id_token": "fake-token"}, format="json"
    )
    assert response.status_code == 400
    assert "acknowledge" in response.json()["error"]
    assert not Account.objects.filter(email="g@example.com").exists()


@pytest.mark.django_db
def test_google_new_account_with_acknowledgment_stores_record(
    settings, monkeypatch
):
    settings.GOOGLE_OAUTH_CLIENT_ID = "client-123"
    _stub_google(monkeypatch)
    response = APIClient().post(
        GOOGLE,
        {"id_token": "fake-token", "terms_privacy_acknowledged": True},
        format="json",
    )
    assert response.status_code == 200
    account = Account.objects.get(email="g@example.com")
    assert account.terms_accepted_version == TERMS_VERSION
    assert account.privacy_accepted_version == PRIVACY_VERSION
    assert account.terms_privacy_accepted_at is not None


@pytest.mark.django_db
def test_google_existing_account_signs_in_without_acknowledgment(
    settings, monkeypatch
):
    settings.GOOGLE_OAUTH_CLIENT_ID = "client-123"
    Account.objects.create_user(
        email="g@example.com", password="longpassword1", email_verified=True
    )
    _stub_google(monkeypatch)
    response = APIClient().post(
        GOOGLE, {"id_token": "fake-token"}, format="json"
    )
    assert response.status_code == 200
    assert response.json()["account"]["email"] == "g@example.com"
