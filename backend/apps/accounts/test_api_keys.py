"""Tests for public API key management (#260).

Keys are managed under the account's session/token auth, never under
an API key itself, so a leaked key cannot mint more keys. The raw key
is returned only at creation (and rotation); list payloads carry the
prefix only, and the hash is never exposed.
"""

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Account, ApiKey


def _make_account(email="owner@example.com"):
    return Account.objects.create_user(email=email, password="longpassword1")


def _auth_client(account):
    client = APIClient()
    token = client.post(
        "/api/auth/login/",
        {"email": account.email, "password": "longpassword1"},
        format="json",
    ).json()["token"]
    client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    return client


@pytest.mark.django_db
def test_create_key_returns_raw_key_once():
    client = _auth_client(_make_account())
    response = client.post(
        "/api/auth/api-keys/", {"name": "CI runner"}, format="json"
    )
    assert response.status_code == 201
    body = response.json()
    assert body["key"].startswith("ss_")
    assert body["name"] == "CI runner"
    assert body["key_prefix"] == body["key"][:12]
    assert body["revoked_at"] is None
    # The stored row holds a hash, never the raw key.
    stored = ApiKey.objects.get(pk=body["id"])
    assert stored.key_hash != body["key"]
    assert len(stored.key_hash) == 64
    # The raw key is never returned again: the list carries the
    # prefix only.
    listed = client.get("/api/auth/api-keys/").json()
    assert len(listed) == 1
    assert "key" not in listed[0]
    assert listed[0]["key_prefix"] == body["key_prefix"]


@pytest.mark.django_db
def test_create_key_requires_a_name():
    client = _auth_client(_make_account())
    assert client.post("/api/auth/api-keys/", {"name": "  "}, format="json").status_code == 400
    assert client.post("/api/auth/api-keys/", {}, format="json").status_code == 400


@pytest.mark.django_db
def test_create_key_requires_login():
    client = APIClient()
    assert client.post(
        "/api/auth/api-keys/", {"name": "x"}, format="json"
    ).status_code == 401


@pytest.mark.django_db
def test_at_most_ten_active_keys():
    account = _make_account()
    client = _auth_client(account)
    for i in range(ApiKey.MAX_ACTIVE_PER_ACCOUNT):
        assert client.post(
            "/api/auth/api-keys/", {"name": f"key {i}"}, format="json"
        ).status_code == 201
    response = client.post(
        "/api/auth/api-keys/", {"name": "one too many"}, format="json"
    )
    assert response.status_code == 409
    # Revoking one frees a slot.
    key_id = client.get("/api/auth/api-keys/").json()[0]["id"]
    assert client.post(
        f"/api/auth/api-keys/{key_id}/revoke/", {}, format="json"
    ).status_code == 200
    assert client.post(
        "/api/auth/api-keys/", {"name": "replacement"}, format="json"
    ).status_code == 201


@pytest.mark.django_db
def test_revoke_stops_the_key_working():
    account = _make_account()
    client = _auth_client(account)
    key, raw_key = ApiKey.generate(account, "doomed")
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {raw_key}")
    assert api.get("/api/v1/documents/").status_code == 200
    response = client.post(
        f"/api/auth/api-keys/{key.id}/revoke/", {}, format="json"
    )
    assert response.status_code == 200
    assert response.json()["revoked_at"] is not None
    # Same key, same generic 401 as an unknown key.
    assert api.get("/api/v1/documents/").status_code == 401
    assert api.get("/api/v1/documents/").json() == {"error": "invalid API key"}
    # Revoking twice is a conflict, not a silent no-op.
    assert client.post(
        f"/api/auth/api-keys/{key.id}/revoke/", {}, format="json"
    ).status_code == 409


@pytest.mark.django_db
def test_rotate_replaces_the_key():
    account = _make_account()
    client = _auth_client(account)
    key, raw_key = ApiKey.generate(account, "rotating")
    response = client.post(
        f"/api/auth/api-keys/{key.id}/rotate/", {}, format="json"
    )
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "rotating"
    assert body["key"].startswith("ss_")
    assert body["key"] != raw_key
    assert body["id"] != str(key.id)
    # The old key is revoked; the new one works.
    old = APIClient()
    old.credentials(HTTP_AUTHORIZATION=f"Bearer {raw_key}")
    assert old.get("/api/v1/documents/").status_code == 401
    new = APIClient()
    new.credentials(HTTP_AUTHORIZATION=f"Bearer {body['key']}")
    assert new.get("/api/v1/documents/").status_code == 200
    assert ApiKey.objects.get(pk=key.id).revoked_at is not None
    # A revoked key cannot be rotated.
    assert client.post(
        f"/api/auth/api-keys/{key.id}/rotate/", {}, format="json"
    ).status_code == 409


@pytest.mark.django_db
def test_keys_are_scoped_per_account():
    first = _auth_client(_make_account("first@example.com"))
    second_account = _make_account("second@example.com")
    key, _ = ApiKey.generate(second_account, "not yours")
    # The other account's key id answers 404, not 403: key ids never
    # leak across accounts.
    assert first.post(
        f"/api/auth/api-keys/{key.id}/revoke/", {}, format="json"
    ).status_code == 404
    assert first.post(
        f"/api/auth/api-keys/{key.id}/rotate/", {}, format="json"
    ).status_code == 404
    assert first.get("/api/auth/api-keys/").json() == []
