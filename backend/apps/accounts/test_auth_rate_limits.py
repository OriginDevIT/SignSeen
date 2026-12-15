"""Auth rate limits and shared client-address resolution (#331)."""

import pytest
from django.core import mail
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APIClient

from .models import Account


def _login(client, email="victim@example.com", password="wrong-password", **meta):
    return client.post(
        "/api/auth/login/",
        {"email": email, "password": password},
        format="json",
        **meta,
    )


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.mark.django_db
@override_settings(LOGIN_MAX_FAILED_ATTEMPTS=3, TRUST_CF_CONNECTING_IP=True)
def test_login_throttle_buckets_by_cf_connecting_ip():
    Account.objects.create_user(
        email="victim@example.com", password="longpassword1"
    )
    client = APIClient()
    # Failures from one client address behind the proxy...
    for _ in range(3):
        assert _login(
            client, REMOTE_ADDR="10.0.0.1", HTTP_CF_CONNECTING_IP="1.2.3.4"
        ).status_code == 401
    assert _login(
        client,
        password="longpassword1",
        REMOTE_ADDR="10.0.0.1",
        HTTP_CF_CONNECTING_IP="1.2.3.4",
    ).status_code == 429
    # ...do not throttle a different client address on the same proxy.
    assert _login(
        client,
        password="longpassword1",
        REMOTE_ADDR="10.0.0.1",
        HTTP_CF_CONNECTING_IP="5.6.7.8",
    ).status_code == 200


@pytest.mark.django_db
@override_settings(LOGIN_MAX_FAILED_ATTEMPTS=3, TRUST_CF_CONNECTING_IP=False)
def test_login_throttle_ignores_forged_cf_connecting_ip_when_untrusted():
    Account.objects.create_user(
        email="victim@example.com", password="correct-horse-1"
    )
    client = APIClient()
    # Without Cloudflare in front, rotating a forged header buys no
    # fresh bucket: every attempt keys on the peer address (#352).
    for i in range(3):
        assert _login(
            client,
            REMOTE_ADDR="10.0.0.9",
            HTTP_CF_CONNECTING_IP=f"1.2.3.{i}",
        ).status_code == 401
    assert _login(
        client,
        password="correct-horse-1",
        REMOTE_ADDR="10.0.0.9",
        HTTP_CF_CONNECTING_IP="5.6.7.8",
    ).status_code == 429


@pytest.mark.django_db
@override_settings(
    LOGIN_MAX_FAILED_ATTEMPTS=3,
    TRUST_CF_CONNECTING_IP=False,
    TRUST_PROXY_FORWARDED_FOR=True,
)
def test_login_throttle_buckets_by_forwarded_for():
    Account.objects.create_user(
        email="victim@example.com", password="correct-horse-9"
    )
    client = APIClient()
    # Failures from one client address behind the overwriting
    # proxy (same peer address for every request)...
    for _ in range(3):
        assert _login(
            client,
            REMOTE_ADDR="10.0.0.1",
            HTTP_X_FORWARDED_FOR="203.0.113.5",
        ).status_code == 401
    assert _login(
        client,
        password="correct-horse-9",
        REMOTE_ADDR="10.0.0.1",
        HTTP_X_FORWARDED_FOR="203.0.113.5",
    ).status_code == 429
    # ...do not lock out a different client address on the same
    # proxy, so the shared proxy peer address no longer makes the
    # lockout site-wide (#360).
    assert _login(
        client,
        password="correct-horse-9",
        REMOTE_ADDR="10.0.0.1",
        HTTP_X_FORWARDED_FOR="198.51.100.9",
    ).status_code == 200


@pytest.mark.django_db
@override_settings(
    LOGIN_MAX_FAILED_ATTEMPTS=3, TRUST_PROXY_FORWARDED_FOR=False
)
def test_login_throttle_ignores_spoofed_x_forwarded_for():
    Account.objects.create_user(
        email="victim@example.com", password="longpassword1"
    )
    client = APIClient()
    for i in range(3):
        assert _login(
            client,
            REMOTE_ADDR="10.0.0.2",
            HTTP_X_FORWARDED_FOR=f"9.9.9.{i}",
        ).status_code == 401
    # A fresh spoofed X-Forwarded-For buys no fresh bucket.
    assert _login(
        client,
        password="longpassword1",
        REMOTE_ADDR="10.0.0.2",
        HTTP_X_FORWARDED_FOR="9.9.9.99",
    ).status_code == 429


@pytest.mark.django_db
@override_settings(
    LOGIN_MAX_FAILED_ATTEMPTS=100, LOGIN_MAX_FAILED_ATTEMPTS_PER_EMAIL=3
)
def test_login_per_email_cap_across_addresses():
    Account.objects.create_user(
        email="victim@example.com", password="longpassword1"
    )
    client = APIClient()
    for i in range(3):
        assert _login(client, REMOTE_ADDR=f"10.0.1.{i}").status_code == 401
    # A fourth address is refused too, even with the right password.
    assert _login(
        client, password="longpassword1", REMOTE_ADDR="10.0.1.99"
    ).status_code == 429


@pytest.mark.django_db
@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    PASSWORD_RESET_MAX_PER_IP_EMAIL=2,
    PASSWORD_RESET_MAX_PER_EMAIL=100,
)
def test_password_reset_rate_limited_but_still_200():
    Account.objects.create_user(
        email="owner@example.com", password="longpassword1"
    )
    client = APIClient()
    for _ in range(2):
        assert client.post(
            "/api/auth/password-reset/",
            {"email": "owner@example.com"},
            format="json",
            REMOTE_ADDR="10.0.2.1",
        ).status_code == 200
    assert len(mail.outbox) == 2
    # Capped: same 200, no further mail.
    assert client.post(
        "/api/auth/password-reset/",
        {"email": "owner@example.com"},
        format="json",
        REMOTE_ADDR="10.0.2.1",
    ).status_code == 200
    assert len(mail.outbox) == 2
    # Another address still gets mail.
    assert client.post(
        "/api/auth/password-reset/",
        {"email": "owner@example.com"},
        format="json",
        REMOTE_ADDR="10.0.2.2",
    ).status_code == 200
    assert len(mail.outbox) == 3


@pytest.mark.django_db
@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    PASSWORD_RESET_MAX_PER_IP_EMAIL=100,
    PASSWORD_RESET_MAX_PER_EMAIL=2,
)
def test_password_reset_per_email_cap_across_addresses():
    Account.objects.create_user(
        email="owner@example.com", password="longpassword1"
    )
    client = APIClient()
    for i in range(2):
        assert client.post(
            "/api/auth/password-reset/",
            {"email": "owner@example.com"},
            format="json",
            REMOTE_ADDR=f"10.0.3.{i}",
        ).status_code == 200
    assert client.post(
        "/api/auth/password-reset/",
        {"email": "owner@example.com"},
        format="json",
        REMOTE_ADDR="10.0.3.99",
    ).status_code == 200
    assert len(mail.outbox) == 2


@pytest.mark.django_db
@override_settings(SIGNUP_MAX_PER_IP_EMAIL=3)
def test_signup_rate_limited_and_duplicate_stays_409():
    client = APIClient()
    body = {"email": "new@example.com", "password": "longpassword1", "terms_privacy_acknowledged": True}
    assert client.post(
        "/api/auth/signup/", body, format="json", REMOTE_ADDR="10.0.4.1"
    ).status_code == 201
    # Inside the cap the duplicate answer is still 409.
    assert client.post(
        "/api/auth/signup/", body, format="json", REMOTE_ADDR="10.0.4.1"
    ).status_code == 409
    assert client.post(
        "/api/auth/signup/", body, format="json", REMOTE_ADDR="10.0.4.1"
    ).status_code == 409
    # Past the cap: 429.
    assert client.post(
        "/api/auth/signup/", body, format="json", REMOTE_ADDR="10.0.4.1"
    ).status_code == 429
    # A different address is unaffected (still the duplicate 409).
    assert client.post(
        "/api/auth/signup/", body, format="json", REMOTE_ADDR="10.0.4.2"
    ).status_code == 409
