"""Structured security-event logging (#340)."""

import logging

import pytest
from django.core.cache import cache
from django.test import override_settings
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from .models import Account, SsoIdentity, SsoProvider
from .sso_views import _resolve_account


@pytest.fixture
def security_records(caplog):
    caplog.set_level(logging.INFO, logger="signseen.security")
    return caplog


def _events(caplog):
    return [
        record.event
        for record in caplog.records
        if record.name == "signseen.security"
    ]


def _signup(client, email="owner@example.com"):
    return client.post(
        "/api/auth/signup/",
        {"email": email, "password": "longpassword1", "terms_privacy_acknowledged": True},
        format="json",
    )


@pytest.mark.django_db
def test_signup_and_failed_login_are_logged(security_records):
    client = APIClient()
    assert _signup(client).status_code == 201
    assert client.post(
        "/api/auth/login/",
        {"email": "owner@example.com", "password": "wrong-password"},
        format="json",
    ).status_code == 401
    assert _events(security_records) == [
        "account.signup",
        "auth.login_failed",
    ]
    # No secret value in any record.
    for record in security_records.records:
        assert "longpassword1" not in record.getMessage()
        assert "wrong-password" not in record.getMessage()
    failed = [
        r for r in security_records.records
        if r.name == "signseen.security"
    ][-1]
    account = Account.objects.get(email="owner@example.com")
    assert failed.account_id == str(account.id)


@pytest.mark.django_db
@override_settings(LOGIN_MAX_FAILED_ATTEMPTS=1)
def test_login_lockout_is_logged(security_records):
    cache.clear()
    Account.objects.create_user(
        email="owner@example.com", password="longpassword1"
    )
    client = APIClient()
    body = {"email": "owner@example.com", "password": "wrong-password"}
    assert client.post("/api/auth/login/", body, format="json").status_code == 401
    assert client.post("/api/auth/login/", body, format="json").status_code == 429
    assert "auth.login_lockout" in _events(security_records)
    cache.clear()


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_password_reset_request_and_confirm_are_logged(security_records):
    from django.core import mail

    client = APIClient()
    _signup(client)
    mail.outbox.clear()
    security_records.clear()
    assert client.post(
        "/api/auth/password-reset/",
        {"email": "owner@example.com"},
        format="json",
    ).status_code == 200
    link = next(
        line for line in mail.outbox[0].body.splitlines()
        if "reset-password" in line
    )
    params = dict(
        part.split("=", 1) for part in link.split("?", 1)[1].split("&")
    )
    assert client.post(
        "/api/auth/password-reset/confirm/",
        {
            "uid": params["uid"],
            "token": params["token"],
            "password": "newpassword99",
        },
        format="json",
    ).status_code == 200
    assert _events(security_records) == [
        "auth.password_reset_requested",
        "auth.password_reset_confirmed",
    ]
    for record in security_records.records:
        assert "newpassword99" not in record.getMessage()
        assert params["token"] not in record.getMessage()


@pytest.mark.django_db
def test_account_deletion_and_api_key_events_are_logged(security_records):
    client = APIClient()
    token = _signup(client).json()["token"]
    client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    created = client.post(
        "/api/auth/api-keys/", {"name": "ci"}, format="json"
    )
    assert created.status_code == 201
    raw_key = created.json()["key"]
    key_id = created.json()["id"]
    assert client.post(
        f"/api/auth/api-keys/{key_id}/revoke/"
    ).status_code == 200
    assert client.delete("/api/auth/me/").status_code == 204
    events = _events(security_records)
    assert "api_key.created" in events
    assert "api_key.revoked" in events
    assert "account.deleted" in events
    for record in security_records.records:
        assert raw_key not in record.getMessage()
        assert token not in record.getMessage()


@pytest.mark.django_db
def test_sso_link_is_logged(security_records):
    provider = SsoProvider.objects.create(
        name="Acme Corp",
        issuer="https://idp.example",
        client_id="client-1",
    )
    account = _resolve_account(
        provider,
        {
            "email": "sso@example.com",
            "name": "SSO User",
            "subject": "subject-1",
        },
    )
    assert SsoIdentity.objects.filter(account=account).exists()
    assert _events(security_records) == ["auth.sso_linked"]
    record = [
        r for r in security_records.records
        if r.name == "signseen.security"
    ][0]
    assert record.account_id == str(account.id)
