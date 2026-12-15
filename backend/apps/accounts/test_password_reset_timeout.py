"""Pinned password-reset token lifetime (#343)."""

import pytest
from django.conf import settings
from django.core import mail
from django.test import override_settings
from rest_framework.test import APIClient


def test_password_reset_timeout_is_24_hours():
    assert settings.PASSWORD_RESET_TIMEOUT == 86400


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_reset_token_rejected_past_timeout_accepted_within():
    client = APIClient()
    assert client.post(
        "/api/auth/signup/",
        {"email": "owner@example.com", "password": "longpassword1", "terms_privacy_acknowledged": True},
        format="json",
    ).status_code == 201
    mail.outbox.clear()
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
    body = {
        "uid": params["uid"],
        "token": params["token"],
        "password": "newpassword99",
    }
    # Past the timeout the same token is rejected...
    with override_settings(PASSWORD_RESET_TIMEOUT=-1):
        assert client.post(
            "/api/auth/password-reset/confirm/", body, format="json"
        ).status_code == 400
    # ...and within it, accepted.
    assert client.post(
        "/api/auth/password-reset/confirm/", body, format="json"
    ).status_code == 200
