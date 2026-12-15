"""Tests for the versioned public API (#260).

Covers API-key authentication (including the no-leak failure mode),
the document endpoints, the shared web limits, cancel/void, the
sealed download, per-key rate limits, and the OpenAPI spec kept in
the repo.
"""

import base64
import io
import json
import re

import pymupdf
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import resolve
from rest_framework.test import APIClient

from apps.accounts.models import Account, ApiKey
from apps.signing.models import Document, SigningSession

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
SIG_DATA_URL = "data:image/png;base64," + base64.b64encode(TINY_PNG).decode()
# Pre-signing affirmations (#429) every sign submit must carry.
SIGNER_AFFIRMATIONS = {
    "terms_privacy_assent": True,
    "electronic_signing_consent": True,
    "age_18_confirmation": True,
}


def make_pdf_bytes(text="Test document") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    return doc.tobytes()


def _make_account(email="owner@example.com", tier=Account.Tier.FREE):
    account = Account.objects.create_user(email=email, password="longpassword1", email_verified=True)
    if tier != Account.Tier.FREE:
        account.tier = tier
        account.save(update_fields=["tier"])
    return account


def _api_client(account):
    """An API client authenticated with a fresh key for this account.
    Returns (client, raw_key)."""
    _, raw_key = ApiKey.generate(account, "test key")
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {raw_key}")
    return client, raw_key


def _create_doc(client, title="Contract", signers=None, sender_email=None):
    """Create a draft through the public API. Returns the response."""
    if signers is None:
        signers = [{"name": "Jane", "email": "jane@example.com"}]
    pdf = SimpleUploadedFile(
        "contract.pdf", make_pdf_bytes(), content_type="application/pdf"
    )
    data = {
        "title": title,
        "file": pdf,
        "signers": json.dumps(signers),
    }
    if sender_email is not None:
        data["sender_email"] = sender_email
    return client.post("/api/v1/documents/", data, format="multipart")


def _send_doc(client, doc_id):
    return client.post(f"/api/v1/documents/{doc_id}/send/", {"sender_age_representation": True}, format="json")


def _session_token(session_id):
    return str(SigningSession.objects.get(pk=session_id).token)


def _sign_session(client, token):
    return client.post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    )


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_no_key_is_401():
    response = APIClient().get("/api/v1/documents/")
    assert response.status_code == 401
    assert response.json() == {"error": "an API key is required"}


@pytest.mark.django_db
def test_unknown_key_is_401_without_account_detail():
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Bearer ss_doesnotexist0000000000")
    response = client.get("/api/v1/documents/")
    assert response.status_code == 401
    assert response.json() == {"error": "invalid API key"}


@pytest.mark.django_db
def test_wrong_key_for_a_known_prefix_is_401():
    account = _make_account()
    key, raw_key = ApiKey.generate(account, "real")
    # Same prefix, different secret: still just "invalid API key".
    wrong = raw_key[:-4] + "xxxx"
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {wrong}")
    response = client.get("/api/v1/documents/")
    assert response.status_code == 401
    assert response.json() == {"error": "invalid API key"}
    assert ApiKey.objects.get(pk=key.pk).revoked_at is None


@pytest.mark.django_db
def test_x_api_key_header_authenticates():
    account = _make_account()
    _, raw_key = ApiKey.generate(account, "header key")
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=raw_key)
    assert client.get("/api/v1/documents/").status_code == 200


@pytest.mark.django_db
def test_web_session_token_does_not_authenticate_v1():
    # A DRF authtoken is a web credential: it must not open the
    # public API, which takes API keys only.
    account = _make_account()
    web = APIClient()
    token = web.post(
        "/api/auth/login/",
        {"email": account.email, "password": "longpassword1"},
        format="json",
    ).json()["token"]
    web.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    assert web.get("/api/v1/documents/").status_code == 401


@pytest.mark.django_db
def test_successful_call_stamps_last_used():
    account = _make_account()
    client, _ = _api_client(account)
    assert client.get("/api/v1/documents/").status_code == 200
    key = ApiKey.objects.get(account=account)
    assert key.last_used_at is not None


# ---------------------------------------------------------------------------
# Documents: create / list / detail
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_create_document_makes_an_owned_draft():
    account = _make_account()
    client, _ = _api_client(account)
    response = _create_doc(client)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "draft"
    assert body["title"] == "Contract"
    assert body["sender_email"] == account.email
    assert "signer_list" not in body
    assert body["signers"] == [
        {
            "id": None,
            "signer_name": "Jane",
            "signer_email": "jane@example.com",
            "status": "draft",
            "order": 0,
            "signed_at": None,
            "usable": False,
            "waiting": False,
        }
    ]
    assert body["sealed_available"] is False
    # No credential ever leaks in a v1 payload: no draft token, no
    # signing URL, no session token.
    assert "draft_token" not in body
    assert "signing_url" not in body
    doc = Document.objects.get(pk=body["id"])
    assert doc.owner_id == account.pk


@pytest.mark.django_db
def test_create_document_defaults_sender_email_to_account():
    account = _make_account()
    client, _ = _api_client(account)
    response = _create_doc(client, sender_email=account.email)
    assert response.status_code == 201
    assert response.json()["sender_email"] == account.email


@pytest.mark.django_db
def test_create_document_rejects_another_sender_email():
    account = _make_account()
    client, _ = _api_client(account)
    response = _create_doc(client, sender_email="someone-else@example.com")
    assert response.status_code == 400
    assert "sender_email" in response.json()["error"]


@pytest.mark.django_db
def test_create_document_enforces_signer_cap():
    account = _make_account()
    client, _ = _api_client(account)
    signers = [
        {"name": "", "email": f"s{i}@example.com"} for i in range(3)
    ]
    response = _create_doc(client, signers=signers)
    assert response.status_code == 400
    assert "at most 2 signer(s)" in response.json()["error"]


@pytest.mark.django_db
def test_create_document_rejects_non_pdf():
    account = _make_account()
    client, _ = _api_client(account)
    response = client.post(
        "/api/v1/documents/",
        {
            "title": "Not a PDF",
            "file": SimpleUploadedFile(
                "notes.txt", b"hello", content_type="text/plain"
            ),
            "signers": json.dumps([{"name": "", "email": "jane@example.com"}]),
        },
        format="multipart",
    )
    assert response.status_code == 400


@pytest.mark.django_db
def test_list_documents_is_scoped_and_paginated():
    first = _make_account("first@example.com")
    second = _make_account("second@example.com")
    first_client, _ = _api_client(first)
    second_client, _ = _api_client(second)
    assert _create_doc(first_client, title="First doc").status_code == 201
    assert _create_doc(first_client, title="Second doc").status_code == 201
    assert _create_doc(second_client, title="Other account").status_code == 201
    body = first_client.get("/api/v1/documents/").json()
    assert body["total"] == 2
    assert body["page"] == 1
    assert body["page_size"] == 50
    assert {d["title"] for d in body["documents"]} == {
        "First doc",
        "Second doc",
    }
    # Status filter, and paging bounds.
    assert first_client.get("/api/v1/documents/?status=draft").json()["total"] == 2
    assert first_client.get("/api/v1/documents/?status=signed").json()["total"] == 0
    assert first_client.get("/api/v1/documents/?status=bogus").status_code == 400
    page = first_client.get("/api/v1/documents/?page=2&page_size=1").json()
    assert page["total"] == 2
    assert len(page["documents"]) == 1


@pytest.mark.django_db
def test_document_detail_404s_for_another_account():
    first = _make_account("first@example.com")
    second = _make_account("second@example.com")
    first_client, _ = _api_client(first)
    second_client, _ = _api_client(second)
    doc_id = _create_doc(first_client).json()["id"]
    assert second_client.get(f"/api/v1/documents/{doc_id}/").status_code == 404
    detail = first_client.get(f"/api/v1/documents/{doc_id}/").json()
    assert detail["id"] == doc_id
    assert "draft_token" not in detail
    assert "signing_url" not in detail


# ---------------------------------------------------------------------------
# Send + signers
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_send_creates_sessions_without_exposing_links():
    account = _make_account()
    client, _ = _api_client(account)
    doc_id = _create_doc(client).json()["id"]
    response = _send_doc(client, doc_id)
    assert response.status_code == 201
    body = response.json()
    assert body["document"]["status"] == "pending"
    assert len(body["signers"]) == 1
    signer = body["signers"][0]
    assert signer["signer_email"] == "jane@example.com"
    assert signer["status"] == "pending"
    # The whole response carries no signing link or token, anywhere.
    assert "/s/" not in json.dumps(body)
    assert "token" not in json.dumps(body)
    # A second send is a conflict.
    assert _send_doc(client, doc_id).status_code == 409


@pytest.mark.django_db
def test_send_enforces_the_free_pending_limit():
    account = _make_account()
    client, _ = _api_client(account)
    first = _create_doc(client, title="First").json()["id"]
    second = _create_doc(client, title="Second").json()["id"]
    assert _send_doc(client, first).status_code == 201
    response = _send_doc(client, second)
    assert response.status_code == 409
    assert "1 document pending" in response.json()["error"]


@pytest.mark.django_db
def test_signers_endpoint_tracks_status():
    account = _make_account()
    client, _ = _api_client(account)
    web = APIClient()
    doc_id = _create_doc(client).json()["id"]
    sent = _send_doc(client, doc_id).json()
    session_id = sent["signers"][0]["id"]
    signers = client.get(f"/api/v1/documents/{doc_id}/signers/").json()
    assert len(signers) == 1
    assert signers[0]["status"] == "pending"
    assert signers[0]["signed_at"] is None
    assert "token" not in signers[0]
    assert _sign_session(web, _session_token(session_id)).status_code == 200
    signers = client.get(f"/api/v1/documents/{doc_id}/signers/").json()
    assert signers[0]["status"] == "signed"
    assert signers[0]["signed_at"] is not None


# ---------------------------------------------------------------------------
# Sealed download + cancel
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_sealed_download_before_and_after_signing():
    account = _make_account()
    client, _ = _api_client(account)
    web = APIClient()
    doc_id = _create_doc(client).json()["id"]
    assert client.get(f"/api/v1/documents/{doc_id}/sealed/").status_code == 409
    sent = _send_doc(client, doc_id).json()
    assert client.get(f"/api/v1/documents/{doc_id}/sealed/").status_code == 409
    token = _session_token(sent["signers"][0]["id"])
    assert _sign_session(web, token).status_code == 200
    response = client.get(f"/api/v1/documents/{doc_id}/sealed/")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/pdf"
    content = b"".join(response.streaming_content)
    assert content[:5] == b"%PDF-"
    assert client.get(f"/api/v1/documents/{doc_id}/").json()["sealed_available"] is True


@pytest.mark.django_db
def test_cancel_draft_and_pending():
    account = _make_account()
    client, _ = _api_client(account)
    draft_id = _create_doc(client, title="Draft").json()["id"]
    response = client.post(f"/api/v1/documents/{draft_id}/cancel/", {}, format="json")
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    # Cancelling again is a conflict.
    assert client.post(
        f"/api/v1/documents/{draft_id}/cancel/", {}, format="json"
    ).status_code == 409

    pending_id = _create_doc(client, title="Pending").json()["id"]
    sent = _send_doc(client, pending_id).json()
    session_id = sent["signers"][0]["id"]
    response = client.post(
        f"/api/v1/documents/{pending_id}/cancel/", {}, format="json"
    )
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    # The pending session is voided, so its signing link is dead.
    assert SigningSession.objects.get(pk=session_id).status == "expired"
    web = APIClient()
    assert _sign_session(web, _session_token(session_id)).status_code == 410


@pytest.mark.django_db
def test_cancel_signed_is_rejected():
    account = _make_account()
    client, _ = _api_client(account)
    web = APIClient()
    doc_id = _create_doc(client).json()["id"]
    sent = _send_doc(client, doc_id).json()
    assert _sign_session(web, _session_token(sent["signers"][0]["id"])).status_code == 200
    assert client.get(f"/api/v1/documents/{doc_id}/").json()["status"] == "signed"
    response = client.post(f"/api/v1/documents/{doc_id}/cancel/", {}, format="json")
    assert response.status_code == 409


@pytest.mark.django_db
def test_cancel_other_account_is_404():
    first = _make_account("first@example.com")
    second = _make_account("second@example.com")
    first_client, _ = _api_client(first)
    second_client, _ = _api_client(second)
    doc_id = _create_doc(first_client).json()["id"]
    assert second_client.post(
        f"/api/v1/documents/{doc_id}/cancel/", {}, format="json"
    ).status_code == 404


# ---------------------------------------------------------------------------
# Per-key rate limits
# ---------------------------------------------------------------------------


@pytest.mark.django_db
@override_settings(API_KEY_RATE_LIMIT_MINUTE=2, API_KEY_RATE_LIMIT_HOUR=100)
def test_rate_limit_is_per_key():
    first = _make_account("first@example.com")
    second = _make_account("second@example.com")
    first_client, _ = _api_client(first)
    second_client, _ = _api_client(second)
    assert first_client.get("/api/v1/documents/").status_code == 200
    assert first_client.get("/api/v1/documents/").status_code == 200
    response = first_client.get("/api/v1/documents/")
    assert response.status_code == 429
    assert "rate limit" in response.json()["error"]
    # The other key's bucket is untouched.
    assert second_client.get("/api/v1/documents/").status_code == 200


# ---------------------------------------------------------------------------
# OpenAPI spec kept in the repo
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_openapi_spec_matches_the_routes():
    import yaml

    from pathlib import Path

    spec_path = (
        Path(__file__).resolve().parents[3] / "docs" / "openapi.yaml"
    )
    spec = yaml.safe_load(spec_path.read_text())
    assert spec["openapi"].startswith("3.")
    # Every path in the spec resolves to a real view.
    for path in spec["paths"]:
        concrete = path.replace(
            "{doc_id}", "00000000-0000-0000-0000-000000000000"
        ).replace("{key_id}", "00000000-0000-0000-0000-000000000000")
        concrete = concrete.replace(
            "{endpoint_id}", "00000000-0000-0000-0000-000000000000"
        )
        match = resolve(concrete)
        assert match.func is not None, f"spec path {path} does not resolve"
    # Every v1 route is documented in the spec.
    from django.urls import get_resolver

    def walk(patterns, prefix=""):
        for entry in patterns:
            route = prefix + str(entry.pattern)
            if hasattr(entry, "url_patterns"):
                yield from walk(entry.url_patterns, route)
            else:
                yield "/" + route

    documented = set(spec["paths"])
    live = {
        re.sub(r"<[^:>]+:([^>]+)>", r"{\1}", path)
        for path in walk(get_resolver().url_patterns)
        if path.startswith("/api/v1/")
    }
    assert live <= documented, f"undocumented v1 routes: {live - documented}"


@pytest.mark.django_db
def test_public_api_send_requires_sender_age_representation():
    account = _make_account()
    client, _ = _api_client(account)
    doc_id = _create_doc(client).json()["id"]
    response = client.post(
        f"/api/v1/documents/{doc_id}/send/", {}, format="json"
    )
    assert response.status_code == 400
    assert "sender_age_representation" in response.json()["error"]
    assert Document.objects.get(pk=doc_id).status == "draft"
    # With the representation the same send succeeds.
    assert _send_doc(client, doc_id).status_code == 201
