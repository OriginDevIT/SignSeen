"""Email verification and claim takeover guards (#309)."""

import pytest
from django.core import mail
from django.core.cache import cache
from django.test import override_settings
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.signing.models import Document

from .models import Account, SsoProvider


def _signup(client, email="owner@example.com", password="longpassword1"):
    return client.post(
        "/api/auth/signup/",
        {"email": email, "password": password, "terms_privacy_acknowledged": True},
        format="json",
    )


def _ownerless_doc(email="owner@example.com"):
    return Document.objects.create(
        title="Contract", sender_email=email, owner=None
    )


def _link_params(body, marker):
    link = next(line for line in body.splitlines() if marker in line)
    query = link.split("?", 1)[1]
    return dict(part.split("=", 1) for part in query.split("&"))


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_signup_is_unverified_and_claims_nothing_until_verified():
    doc = _ownerless_doc()
    client = APIClient()
    response = _signup(client)
    assert response.status_code == 201
    assert response.json()["account"]["email_verified"] is False
    doc.refresh_from_db()
    assert doc.owner is None
    # Login does not claim either while unverified.
    assert client.post(
        "/api/auth/login/",
        {"email": "owner@example.com", "password": "longpassword1"},
        format="json",
    ).status_code == 200
    doc.refresh_from_db()
    assert doc.owner is None
    # The emailed link verifies and claims.
    assert len(mail.outbox) == 1
    params = _link_params(mail.outbox[0].body, "verify-email")
    assert client.post(
        "/api/auth/verify-email/",
        {"uid": params["uid"], "token": params["token"]},
        format="json",
    ).status_code == 200
    account = Account.objects.get(email="owner@example.com")
    assert account.email_verified is True
    doc.refresh_from_db()
    assert doc.owner == account


@pytest.mark.django_db
def test_verify_email_rejects_forged_and_expired_tokens(settings):
    client = APIClient()
    _signup(client)
    account = Account.objects.get(email="owner@example.com")
    from django.utils.encoding import force_bytes
    from django.utils.http import urlsafe_base64_encode

    from .views import _verification_token

    uid = urlsafe_base64_encode(force_bytes(str(account.pk)))
    assert client.post(
        "/api/auth/verify-email/",
        {"uid": uid, "token": "forged"},
        format="json",
    ).status_code == 400
    settings.EMAIL_VERIFICATION_TIMEOUT_SECONDS = -1
    assert client.post(
        "/api/auth/verify-email/",
        {"uid": uid, "token": _verification_token(account)},
        format="json",
    ).status_code == 400
    account.refresh_from_db()
    assert account.email_verified is False


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_resend_verification_is_rate_limited(settings):
    cache.clear()
    settings.EMAIL_VERIFICATION_RESEND_MAX = 2
    client = APIClient()
    token = _signup(client).json()["token"]
    mail.outbox.clear()
    client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    for _ in range(2):
        assert client.post("/api/auth/verify-email/resend/").status_code == 200
    assert client.post("/api/auth/verify-email/resend/").status_code == 429
    assert len(mail.outbox) == 2
    cache.clear()


@pytest.mark.django_db
def test_google_link_to_unverified_account_kills_password_and_tokens(
    settings, monkeypatch
):
    settings.GOOGLE_OAUTH_CLIENT_ID = "client-123"
    client = APIClient()
    pre_token = _signup(client).json()["token"]
    doc = _ownerless_doc()
    monkeypatch.setattr(
        "apps.accounts.views.verify_google_id_token",
        lambda token: {"email": "owner@example.com", "name": "Owner"},
    )
    response = client.post(
        "/api/auth/google/", {"id_token": "fake"}, format="json"
    )
    assert response.status_code == 200
    account = Account.objects.get(email="owner@example.com")
    assert account.email_verified is True
    assert not account.has_usable_password()
    # The pre-registration session token is dead; the fresh one works.
    assert not Token.objects.filter(key=pre_token).exists()
    assert response.json()["token"] != pre_token
    doc.refresh_from_db()
    assert doc.owner == account
    # The pre-registered password no longer signs in.
    assert client.post(
        "/api/auth/login/",
        {"email": "owner@example.com", "password": "longpassword1"},
        format="json",
    ).status_code == 401


@pytest.mark.django_db
def test_google_created_account_starts_verified(settings, monkeypatch):
    settings.GOOGLE_OAUTH_CLIENT_ID = "client-123"
    monkeypatch.setattr(
        "apps.accounts.views.verify_google_id_token",
        lambda token: {"email": "g@example.com", "name": "G"},
    )
    response = APIClient().post(
        "/api/auth/google/",
        {"id_token": "fake", "terms_privacy_acknowledged": True},
        format="json",
    )
    assert response.status_code == 200
    assert response.json()["account"]["email_verified"] is True


@pytest.mark.django_db
def test_google_link_to_verified_account_keeps_password(settings, monkeypatch):
    settings.GOOGLE_OAUTH_CLIENT_ID = "client-123"
    client = APIClient()
    _signup(client)
    account = Account.objects.get(email="owner@example.com")
    account.email_verified = True
    account.save(update_fields=["email_verified"])
    monkeypatch.setattr(
        "apps.accounts.views.verify_google_id_token",
        lambda token: {"email": "owner@example.com", "name": "Owner"},
    )
    assert client.post(
        "/api/auth/google/", {"id_token": "fake"}, format="json"
    ).status_code == 200
    assert client.post(
        "/api/auth/login/",
        {"email": "owner@example.com", "password": "longpassword1"},
        format="json",
    ).status_code == 200


@pytest.mark.django_db
def test_signup_refused_for_sso_enforced_domain():
    SsoProvider.objects.create(
        name="Enforced Org",
        issuer="https://enforced.example",
        client_id="client-enforced",
        domain="enforced.example",
        enforce_sso=True,
    )
    response = _signup(APIClient(), email="user@enforced.example")
    assert response.status_code == 403
    assert not Account.objects.filter(email="user@enforced.example").exists()


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_password_reset_verifies_and_claims():
    doc = _ownerless_doc()
    client = APIClient()
    _signup(client)
    mail.outbox.clear()
    assert client.post(
        "/api/auth/password-reset/",
        {"email": "owner@example.com"},
        format="json",
    ).status_code == 200
    params = _link_params(mail.outbox[0].body, "reset-password")
    assert client.post(
        "/api/auth/password-reset/confirm/",
        {
            "uid": params["uid"],
            "token": params["token"],
            "password": "newpassword99",
        },
        format="json",
    ).status_code == 200
    account = Account.objects.get(email="owner@example.com")
    assert account.email_verified is True
    doc.refresh_from_db()
    assert doc.owner == account


@pytest.mark.django_db
def test_unverified_account_deletion_keeps_ownerless_documents():
    doc = _ownerless_doc()
    client = APIClient()
    token = _signup(client).json()["token"]
    client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    assert client.delete("/api/auth/me/").status_code == 204
    assert Document.objects.filter(pk=doc.pk).exists()
