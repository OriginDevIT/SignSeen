"""Session token maximum age (#337)."""

from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from .models import Account


def _account_with_token(age_days=0):
    account = Account.objects.create_user(
        email="owner@example.com", password="longpassword1"
    )
    token = Token.objects.create(user=account)
    if age_days:
        Token.objects.filter(pk=token.pk).update(
            created=timezone.now() - timedelta(days=age_days)
        )
        token.refresh_from_db()
    return account, token


@pytest.mark.django_db
def test_fresh_token_authenticates():
    _, token = _account_with_token(age_days=29)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    assert client.get("/api/auth/me/").status_code == 200


@pytest.mark.django_db
def test_expired_token_answers_401_and_is_deleted():
    _, token = _account_with_token(age_days=31)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    response = client.get("/api/auth/me/")
    assert response.status_code == 401
    assert not Token.objects.filter(key=token.key).exists()


@pytest.mark.django_db
def test_login_after_expiry_mints_fresh_token():
    _, old = _account_with_token(age_days=31)
    client = APIClient()
    response = client.post(
        "/api/auth/login/",
        {"email": "owner@example.com", "password": "longpassword1"},
        format="json",
    )
    assert response.status_code == 200
    new_key = response.json()["token"]
    assert new_key != old.key
    client.credentials(HTTP_AUTHORIZATION=f"Token {new_key}")
    assert client.get("/api/auth/me/").status_code == 200


@pytest.mark.django_db
def test_max_age_is_configurable(settings):
    settings.AUTH_TOKEN_MAX_AGE_SECONDS = 3600
    account = Account.objects.create_user(
        email="owner@example.com", password="longpassword1"
    )
    token = Token.objects.create(user=account)
    Token.objects.filter(pk=token.pk).update(
        created=timezone.now() - timedelta(hours=2)
    )
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    assert client.get("/api/auth/me/").status_code == 401


@pytest.mark.django_db
def test_logout_still_invalidates_token():
    _, token = _account_with_token()
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    assert client.post("/api/auth/logout/").status_code == 200
    assert client.get("/api/auth/me/").status_code == 401
    assert not Token.objects.filter(key=token.key).exists()
