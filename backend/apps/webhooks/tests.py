"""Tests for signed webhooks for document events (#261).

Covers subscription management (web login only), the HMAC
signature and replay protection, the event payloads (no signing
links, session tokens, or secrets), emission for sent / viewed /
signed / completed / declined / expired, delivery with backoff
retries and auto-disable, the decline endpoint, and the OpenAPI
spec entries for the management routes.
"""

import base64
import json
from datetime import timedelta
from unittest import mock

import pymupdf
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import resolve
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Account, ApiKey
from apps.signing.models import AuditEvent, Document, SigningSession

from .delivery import attempt_delivery
from .events import EVENT_TYPES, build_payload, emit_event
from .models import WebhookDelivery, WebhookEndpoint
from .signing import SIGNATURE_HEADER, TIMESTAMP_HEADER, verify_signature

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

RECEIVER_URL = "https://receiver.example.com/hooks/signseen"


def make_pdf_bytes(text="Test document") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    return doc.tobytes()


def _make_account(email="owner@example.com"):
    return Account.objects.create_user(email=email, password="longpassword1", email_verified=True)


def _web_client(account):
    """A client logged in with the account's web (DRF token) auth."""
    client = APIClient()
    token = client.post(
        "/api/auth/login/",
        {"email": account.email, "password": "longpassword1"},
        format="json",
    ).json()["token"]
    client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    return client


def _api_client(account):
    _, raw_key = ApiKey.generate(account, "test key")
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {raw_key}")
    return client


def _create_doc(client, title="Contract"):
    pdf = SimpleUploadedFile(
        "contract.pdf", make_pdf_bytes(), content_type="application/pdf"
    )
    return client.post(
        "/api/v1/documents/",
        {
            "title": title,
            "file": pdf,
            "signers": json.dumps([{"name": "Jane", "email": "jane@example.com"}]),
        },
        format="multipart",
    )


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


def _mock_urlopen_ok(mock_urlopen, status=200):
    """Point a patched delivery opener at a fake 2xx receiver."""
    response = mock.MagicMock()
    response.status = status
    mock_urlopen.return_value.__enter__.return_value = response
    mock_urlopen.side_effect = None
    return mock_urlopen


def _create_endpoint(web_client, url=RECEIVER_URL, events=None):
    body = {"url": url}
    if events is not None:
        body["events"] = events
    response = web_client.post("/api/auth/webhooks/", body, format="json")
    assert response.status_code == 201, response.json()
    return response.json()


def _emit_on_commit():
    """Run a block with on_commit callbacks executed on exit.

    Emission is deferred with transaction.on_commit so a rolled-back
    ceremony emits nothing - but pytest-django runs each test inside
    a transaction that never commits, so without this the callbacks
    would never fire during a test. This executes them on exit,
    exactly as a real commit would.
    """
    return TestCase.captureOnCommitCallbacks(execute=True)


@pytest.fixture(autouse=True)
def _receiver_answers_200():
    """Deliveries attempted during a test hit a fake receiver that
    answers 200, so no test ever touches the real network. The
    receiver host is a documentation name that does not resolve to
    a public address, so the SSRF guard runs in its local
    development mode here; the guard tests below turn it back on
    explicitly. First attempts run synchronously here so delivery
    outcomes are deterministic; the async tests turn that back on
    explicitly. Tests for the failure paths patch the opener
    again, inside the test."""
    with override_settings(
        URL_FETCH_ALLOW_PRIVATE=True, WEBHOOK_DELIVERY_ASYNC=False
    ):
        with mock.patch("apps.webhooks.delivery._open") as mock_urlopen:
            _mock_urlopen_ok(mock_urlopen)
            yield mock_urlopen


# ---------------------------------------------------------------------------
# Subscription management
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_management_requires_web_login():
    response = APIClient().get("/api/auth/webhooks/")
    assert response.status_code == 401
    # An API key is a document credential, not a login: it must not
    # register webhook endpoints.
    account = _make_account()
    api_client = _api_client(account)
    assert api_client.get("/api/auth/webhooks/").status_code == 401


@pytest.mark.django_db
def test_create_returns_the_secret_once_and_stores_it_encrypted():
    account = _make_account()
    web = _web_client(account)
    body = _create_endpoint(web)
    raw_secret = body["secret"]
    assert raw_secret.startswith("whsec_")
    assert body["secret_prefix"] == raw_secret[:12]
    assert body["url"] == RECEIVER_URL
    assert body["events"] == EVENT_TYPES
    assert body["is_active"] is True
    assert body["consecutive_failures"] == 0
    # The stored value is ciphertext, not the secret: the raw secret
    # is recoverable only through the server key, and the list/detail
    # payloads never carry it (or the ciphertext).
    endpoint = WebhookEndpoint.objects.get(pk=body["id"])
    assert endpoint.secret_encrypted != raw_secret
    assert endpoint.reveal_secret() == raw_secret
    listed = web.get("/api/auth/webhooks/").json()
    assert len(listed) == 1
    assert "secret" not in listed[0]
    assert "secret_encrypted" not in listed[0]
    detail = web.get(f"/api/auth/webhooks/{body['id']}/").json()
    assert "secret" not in detail
    assert "secret_encrypted" not in detail


@pytest.mark.django_db
def test_create_validates_url_and_events():
    account = _make_account()
    web = _web_client(account)
    assert web.post(
        "/api/auth/webhooks/", {"url": "ftp://example.com/hook"}, format="json"
    ).status_code == 400
    # Plain http to a public host would send signed payloads in the
    # clear: rejected. Loopback http is local development only.
    assert web.post(
        "/api/auth/webhooks/", {"url": "http://example.com/hook"}, format="json"
    ).status_code == 400
    assert web.post(
        "/api/auth/webhooks/",
        {"url": "https://user:pass@example.com/hook"},
        format="json",
    ).status_code == 400
    assert web.post(
        "/api/auth/webhooks/",
        {"url": RECEIVER_URL, "events": ["document.bogus"]},
        format="json",
    ).status_code == 400
    assert web.post(
        "/api/auth/webhooks/",
        {"url": RECEIVER_URL, "events": []},
        format="json",
    ).status_code == 400
    assert web.post(
        "/api/auth/webhooks/",
        {"url": RECEIVER_URL, "events": "document.sent"},
        format="json",
    ).status_code == 400
    # Loopback http is a local-development allowance only: without
    # the development flag the SSRF guard refuses it, with the flag
    # it registers.
    with override_settings(URL_FETCH_ALLOW_PRIVATE=False):
        assert web.post(
            "/api/auth/webhooks/",
            {"url": "http://127.0.0.1:9000/hook"},
            format="json",
        ).status_code == 400
    created = _create_endpoint(web, url="http://127.0.0.1:9000/hook")
    assert created["url"] == "http://127.0.0.1:9000/hook"


@pytest.mark.django_db
def test_endpoints_are_scoped_to_the_account():
    first = _make_account("first@example.com")
    second = _make_account("second@example.com")
    first_web = _web_client(first)
    second_web = _web_client(second)
    endpoint_id = _create_endpoint(first_web)["id"]
    assert second_web.get(f"/api/auth/webhooks/{endpoint_id}/").status_code == 404
    assert second_web.post(
        f"/api/auth/webhooks/{endpoint_id}/rotate/", {}, format="json"
    ).status_code == 404
    assert second_web.get(
        f"/api/auth/webhooks/{endpoint_id}/deliveries/"
    ).status_code == 404
    assert second_web.delete(
        f"/api/auth/webhooks/{endpoint_id}/"
    ).status_code == 404
    assert WebhookEndpoint.objects.filter(pk=endpoint_id).exists()


@pytest.mark.django_db
def test_patch_reactivates_and_resets_failures():
    account = _make_account()
    web = _web_client(account)
    endpoint_id = _create_endpoint(web)["id"]
    endpoint = WebhookEndpoint.objects.get(pk=endpoint_id)
    endpoint.is_active = False
    endpoint.disabled_at = timezone.now()
    endpoint.consecutive_failures = 4
    endpoint.save()
    body = web.patch(
        f"/api/auth/webhooks/{endpoint_id}/",
        {"is_active": True},
        format="json",
    ).json()
    assert body["is_active"] is True
    assert body["consecutive_failures"] == 0
    assert body["disabled_at"] is None
    body = web.patch(
        f"/api/auth/webhooks/{endpoint_id}/",
        {"url": "https://receiver.example.com/other", "events": ["document.signed"]},
        format="json",
    ).json()
    assert body["url"] == "https://receiver.example.com/other"
    assert body["events"] == ["document.signed"]
    assert web.patch(
        f"/api/auth/webhooks/{endpoint_id}/",
        {"is_active": "yes"},
        format="json",
    ).status_code == 400


@pytest.mark.django_db
def test_delete_removes_the_endpoint():
    account = _make_account()
    web = _web_client(account)
    endpoint_id = _create_endpoint(web)["id"]
    assert web.delete(f"/api/auth/webhooks/{endpoint_id}/").status_code == 204
    assert web.get(f"/api/auth/webhooks/{endpoint_id}/").status_code == 404


@pytest.mark.django_db
def test_rotate_mints_a_new_secret_and_invalidates_the_old():
    account = _make_account()
    web = _web_client(account)
    created = _create_endpoint(web)
    old_secret = created["secret"]
    rotated = web.post(
        f"/api/auth/webhooks/{created['id']}/rotate/", {}, format="json"
    ).json()
    new_secret = rotated["secret"]
    assert new_secret != old_secret
    assert new_secret.startswith("whsec_")
    endpoint = WebhookEndpoint.objects.get(pk=created["id"])
    assert endpoint.reveal_secret() == new_secret
    assert endpoint.secret_prefix == new_secret[:12]


@pytest.mark.django_db
def test_at_most_ten_active_endpoints():
    account = _make_account()
    web = _web_client(account)
    for i in range(WebhookEndpoint.MAX_ACTIVE_PER_ACCOUNT):
        _create_endpoint(web, url=f"https://receiver.example.com/hook-{i}")
    response = web.post(
        "/api/auth/webhooks/",
        {"url": "https://receiver.example.com/hook-11"},
        format="json",
    )
    assert response.status_code == 409


# ---------------------------------------------------------------------------
# Signing: HMAC over payload + timestamp, replay protection
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_signature_verifies_and_rejects_tampering_and_replays():
    from .signing import signature_headers

    secret = "whsec_test-secret"
    body = b'{"type":"document.sent","document_id":"abc"}'
    headers, timestamp = signature_headers(secret, body, timestamp=1_700_000_000)
    assert verify_signature(
        secret, body, headers[SIGNATURE_HEADER],
        headers[TIMESTAMP_HEADER], now=1_700_000_000,
    ) is True
    # Tampered payload.
    assert verify_signature(
        secret, b'{"type":"document.signed","document_id":"abc"}',
        headers[SIGNATURE_HEADER], headers[TIMESTAMP_HEADER],
        now=1_700_000_000,
    ) is False
    # Wrong secret.
    assert verify_signature(
        "whsec_other", body, headers[SIGNATURE_HEADER],
        headers[TIMESTAMP_HEADER], now=1_700_000_000,
    ) is False
    # Stale timestamp: a valid signature replayed 6 minutes later.
    assert verify_signature(
        secret, body, headers[SIGNATURE_HEADER],
        headers[TIMESTAMP_HEADER], now=1_700_000_000 + 360,
    ) is False
    # Missing or malformed header.
    assert verify_signature(secret, body, None, now=1_700_000_000) is False
    assert verify_signature(
        secret, body, "v1=deadbeef", now=1_700_000_000
    ) is False
    # Timestamp header disagreeing with the signature value.
    assert verify_signature(
        secret, body, headers[SIGNATURE_HEADER], "1700000001",
        now=1_700_000_000,
    ) is False


# ---------------------------------------------------------------------------
# Payloads: event type, document id, signer status, timestamps -
# and no signing links, session tokens, or secrets
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_payload_carries_status_and_no_credentials():
    account = _make_account()
    client = _api_client(account)
    doc_id = _create_doc(client).json()["id"]
    with _emit_on_commit():
        _send_doc(client, doc_id)
    doc = Document.objects.prefetch_related("sessions").get(pk=doc_id)
    session = doc.sessions.get()
    payload = build_payload("document.signed", doc, session=session)
    assert payload["type"] == "document.signed"
    assert payload["document_id"] == str(doc.id)
    assert payload["document_title"] == "Contract"
    assert payload["document_status"] == "pending"
    assert payload["created_at"]
    assert payload["signer"]["id"] == str(session.id)
    assert payload["signer"]["status"] == "pending"
    assert payload["signers"][0]["email"] == "jane@example.com"
    dumped = json.dumps(payload)
    for forbidden in (
        "token",
        "draft_token",
        "signing_url",
        "secret",
        "whsec_",
        "/s/",
    ):
        assert forbidden not in dumped


# ---------------------------------------------------------------------------
# Emission: sent / viewed / signed / completed / declined / expired
# ---------------------------------------------------------------------------


def _deliveries_for(account, event_type=None):
    query = WebhookDelivery.objects.filter(endpoint__account=account)
    if event_type:
        query = query.filter(event_type=event_type)
    return query


@pytest.mark.django_db
def test_send_emits_a_signed_delivery(_receiver_answers_200):
    account = _make_account()
    web = _web_client(account)
    created = _create_endpoint(web)
    client = _api_client(account)
    doc_id = _create_doc(client).json()["id"]
    with _emit_on_commit():
        assert _send_doc(client, doc_id).status_code == 201
    deliveries = _deliveries_for(account, "document.sent")
    assert deliveries.count() == 1
    delivery = deliveries.get()
    assert delivery.status == "delivered"
    assert delivery.attempts == 1
    assert delivery.last_status_code == 200
    assert delivery.delivered_at is not None
    assert str(delivery.document_id) == doc_id
    assert delivery.payload["type"] == "document.sent"
    assert delivery.payload["id"] == str(delivery.event_id)
    # The receiver got the signed headers, verifiable with the
    # secret shown once at creation. (urllib capitalises header
    # names on the Request, so the lookup is case-insensitive -
    # the wire names are X-SignSeen-*.)
    request = _receiver_answers_200.call_args[0][0]

    def header(name):
        lowered = {k.lower(): v for k, v in request.headers.items()}
        return lowered[name.lower()]

    assert header("X-Signseen-Event") == "document.sent"
    assert verify_signature(
        created["secret"],
        request.data,
        header(SIGNATURE_HEADER),
        header(TIMESTAMP_HEADER),
    ) is True


@pytest.mark.django_db
def test_view_sign_and_complete_emit_in_order():
    account = _make_account()
    web = _web_client(account)
    _create_endpoint(web)
    client = _api_client(account)
    anon = APIClient()
    doc_id = _create_doc(client).json()["id"]
    with _emit_on_commit():
        sent = _send_doc(client, doc_id).json()
    session_id = sent["signers"][0]["id"]
    token = _session_token(session_id)
    with _emit_on_commit():
        assert anon.get(f"/api/sessions/{token}/").status_code == 200
    assert _deliveries_for(account, "document.viewed").count() == 1
    # A second view is not a first view: no second event.
    assert anon.get(f"/api/sessions/{token}/").status_code == 200
    assert _deliveries_for(account, "document.viewed").count() == 1
    with _emit_on_commit():
        assert _sign_session(anon, token).status_code == 200
    assert _deliveries_for(account, "document.signed").count() == 1
    assert _deliveries_for(account, "document.completed").count() == 1
    completed = _deliveries_for(account, "document.completed").get()
    assert completed.payload["document_status"] == "signed"
    assert completed.payload["signer"]["status"] == "signed"
    assert completed.payload["signer"]["signed_at"] is not None


@pytest.mark.django_db
def test_unsubscribed_events_and_disabled_endpoints_emit_nothing():
    account = _make_account()
    web = _web_client(account)
    _create_endpoint(web, events=["document.sent"])
    client = _api_client(account)
    doc_id = _create_doc(client).json()["id"]
    with _emit_on_commit():
        sent = _send_doc(client, doc_id).json()
    assert _deliveries_for(account).count() == 1
    anon = APIClient()
    with _emit_on_commit():
        assert _sign_session(
            anon, _session_token(sent["signers"][0]["id"])
        ).status_code == 200
    # Signed and completed are not subscribed: no further rows.
    assert _deliveries_for(account).count() == 1

    endpoint = WebhookEndpoint.objects.get(account=account)
    endpoint.is_active = False
    endpoint.save(update_fields=["is_active"])
    second_id = _create_doc(client, title="Second").json()["id"]
    # Free tier: the first document is signed, so the second send
    # is allowed (the pending limit only counts pending docs).
    with _emit_on_commit():
        assert _send_doc(client, second_id).status_code == 201
    assert _deliveries_for(account).count() == 1


@pytest.mark.django_db
def test_ownerless_documents_emit_nothing():
    doc = Document.objects.create(
        title="Anonymous",
        sender_email="anon@example.com",
        original_filename="anon.pdf",
        status=Document.Status.PENDING,
    )
    assert emit_event("document.sent", doc) == []
    assert WebhookDelivery.objects.count() == 0


@pytest.mark.django_db
def test_expired_event_from_cleanup():
    account = _make_account()
    web = _web_client(account)
    _create_endpoint(web)
    client = _api_client(account)
    doc_id = _create_doc(client).json()["id"]
    with _emit_on_commit():
        sent = _send_doc(client, doc_id).json()
    session = SigningSession.objects.get(pk=sent["signers"][0]["id"])
    session.expires_at = timezone.now() - timedelta(seconds=1)
    session.save(update_fields=["expires_at"])
    call_command("cleanup_expired")
    session.refresh_from_db()
    assert session.status == "expired"
    expired = _deliveries_for(account, "document.expired")
    assert expired.count() == 1
    assert expired.get().payload["signer"]["id"] == str(session.id)
    # A stale document (30+ days, no pending sessions) expires too,
    # with a document-level event and no signer.
    Document.objects.filter(pk=doc_id).update(
        created_at=timezone.now() - timedelta(days=31)
    )
    call_command("cleanup_expired")
    assert Document.objects.get(pk=doc_id).status == "expired"
    expired = _deliveries_for(account, "document.expired")
    assert expired.count() == 2
    assert any(
        d.payload["signer"] is None for d in expired
    ), "the stale-document event carries no signer"


# ---------------------------------------------------------------------------
# Decline endpoint
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_decline_expires_the_session_and_emits():
    account = _make_account()
    web = _web_client(account)
    _create_endpoint(web)
    client = _api_client(account)
    anon = APIClient()
    doc_id = _create_doc(client).json()["id"]
    with _emit_on_commit():
        sent = _send_doc(client, doc_id).json()
    token = _session_token(sent["signers"][0]["id"])
    with _emit_on_commit():
        response = anon.post(
            f"/api/sessions/{token}/decline/",
            {"reason": "Wrong document"},
            format="json",
        )
    assert response.status_code == 200
    assert response.json()["status"] == "declined"
    assert "token" not in response.json()
    session = SigningSession.objects.get(pk=sent["signers"][0]["id"])
    assert session.status == "expired"
    assert AuditEvent.objects.filter(
        session=session, event_type="session.declined"
    ).exists()
    declined = _deliveries_for(account, "document.declined")
    assert declined.count() == 1
    assert declined.get().payload["reason"] == "Wrong document"
    assert declined.get().payload["signer"]["status"] == "expired"
    # The signing link is dead, and the document stays pending for
    # its other signers (the sender can still cancel it).
    assert _sign_session(anon, token).status_code == 410
    assert anon.post(
        f"/api/sessions/{token}/decline/", {}, format="json"
    ).status_code == 410
    assert Document.objects.get(pk=doc_id).status == "pending"


@pytest.mark.django_db
def test_decline_rejects_bad_reason_and_unknown_token():
    account = _make_account()
    client = _api_client(account)
    anon = APIClient()
    doc_id = _create_doc(client).json()["id"]
    with _emit_on_commit():
        sent = _send_doc(client, doc_id).json()
    token = _session_token(sent["signers"][0]["id"])
    assert anon.post(
        f"/api/sessions/{token}/decline/",
        {"reason": "x" * 501},
        format="json",
    ).status_code == 400
    assert anon.post(
        "/api/sessions/does-not-exist/decline/", {}, format="json"
    ).status_code == 404
    # A signed session cannot be declined.
    assert _sign_session(anon, token).status_code == 200
    assert anon.post(
        f"/api/sessions/{token}/decline/", {}, format="json"
    ).status_code == 410


# ---------------------------------------------------------------------------
# Delivery: retries with backoff, auto-disable, retry command
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_failed_delivery_schedules_a_retry_with_backoff():
    import urllib.error

    account = _make_account()
    web = _web_client(account)
    _create_endpoint(web)
    doc = Document.objects.create(
        title="Retry doc",
        sender_email=account.email,
        owner=account,
        original_filename="retry.pdf",
        status=Document.Status.PENDING,
    )
    with mock.patch(
        "apps.webhooks.delivery._open",
        side_effect=urllib.error.HTTPError(
            RECEIVER_URL, 500, "Server Error", {}, None
        ),
    ):
        deliveries = emit_event("document.sent", doc)
    assert len(deliveries) == 1
    delivery = deliveries[0]
    delivery.refresh_from_db()
    assert delivery.status == "pending"
    assert delivery.attempts == 1
    assert delivery.last_status_code == 500
    assert delivery.last_error == "receiver answered HTTP 500"
    assert delivery.next_attempt_at is not None
    delay = (delivery.next_attempt_at - delivery.created_at).total_seconds()
    assert 55 <= delay <= 65
    endpoint = WebhookEndpoint.objects.get(account=account)
    assert endpoint.consecutive_failures == 1
    assert endpoint.is_active is True


@pytest.mark.django_db
def test_retry_command_delivers_when_due_and_skips_when_not():
    import urllib.error

    account = _make_account()
    web = _web_client(account)
    _create_endpoint(web)
    doc = Document.objects.create(
        title="Retry doc",
        sender_email=account.email,
        owner=account,
        original_filename="retry.pdf",
        status=Document.Status.PENDING,
    )
    with mock.patch(
        "apps.webhooks.delivery._open",
        side_effect=urllib.error.URLError("connection refused"),
    ):
        deliveries = emit_event("document.sent", doc)
    delivery = deliveries[0]
    delivery.refresh_from_db()
    assert delivery.last_status_code is None
    assert delivery.last_error == "connection to the receiver failed"
    # Not due yet: the command attempts nothing.
    with mock.patch(
        "apps.webhooks.delivery._open"
    ) as mock_urlopen:
        _mock_urlopen_ok(mock_urlopen)
        call_command("process_webhook_retries")
        assert mock_urlopen.call_count == 0
    # Due: the command retries and the success resets the counter.
    WebhookDelivery.objects.filter(pk=delivery.pk).update(
        next_attempt_at=timezone.now() - timedelta(seconds=1)
    )
    with mock.patch("apps.webhooks.delivery._open") as mock_urlopen:
        _mock_urlopen_ok(mock_urlopen)
        call_command("process_webhook_retries")
        assert mock_urlopen.call_count == 1
    delivery.refresh_from_db()
    assert delivery.status == "delivered"
    assert delivery.attempts == 2
    endpoint = WebhookEndpoint.objects.get(account=account)
    assert endpoint.consecutive_failures == 0


@pytest.mark.django_db
def test_repeated_failures_disable_the_endpoint():
    import urllib.error

    account = _make_account()
    web = _web_client(account)
    _create_endpoint(web)
    doc = Document.objects.create(
        title="Flaky doc",
        sender_email=account.email,
        owner=account,
        original_filename="flaky.pdf",
        status=Document.Status.PENDING,
    )
    with mock.patch(
        "apps.webhooks.delivery._open",
        side_effect=urllib.error.URLError("connection refused"),
    ):
        for _ in range(5):
            assert len(emit_event("document.sent", doc)) == 1
    endpoint = WebhookEndpoint.objects.get(account=account)
    assert endpoint.consecutive_failures == 5
    assert endpoint.is_active is False
    assert endpoint.disabled_at is not None
    # A disabled endpoint receives nothing further.
    with mock.patch(
        "apps.webhooks.delivery._open"
    ) as mock_urlopen:
        _mock_urlopen_ok(mock_urlopen)
        assert emit_event("document.sent", doc) == []
        assert mock_urlopen.call_count == 0


@pytest.mark.django_db
def test_delivery_gives_up_after_max_attempts():
    import urllib.error

    account = _make_account()
    web = _web_client(account)
    endpoint_id = _create_endpoint(web)["id"]
    endpoint = WebhookEndpoint.objects.get(pk=endpoint_id)
    delivery = WebhookDelivery.objects.create(
        endpoint=endpoint,
        event_type="document.sent",
        payload={"type": "document.sent"},
        attempts=5,
    )
    with mock.patch(
        "apps.webhooks.delivery._open",
        side_effect=urllib.error.URLError("connection refused"),
    ):
        assert attempt_delivery(delivery) is False
    delivery.refresh_from_db()
    assert delivery.attempts == 6
    assert delivery.status == "failed"
    assert delivery.next_attempt_at is None


# ---------------------------------------------------------------------------
# Delivery log endpoint
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_deliveries_endpoint_lists_with_payloads():
    account = _make_account()
    web = _web_client(account)
    endpoint_id = _create_endpoint(web)["id"]
    client = _api_client(account)
    doc_id = _create_doc(client).json()["id"]
    with _emit_on_commit():
        assert _send_doc(client, doc_id).status_code == 201
    body = web.get(f"/api/auth/webhooks/{endpoint_id}/deliveries/").json()
    assert body["total"] == 1
    assert body["page"] == 1
    row = body["deliveries"][0]
    assert row["event_type"] == "document.sent"
    assert row["status"] == "delivered"
    assert row["attempts"] == 1
    assert row["payload"]["document_id"] == doc_id
    assert row["document_id"] == doc_id


# ---------------------------------------------------------------------------
# OpenAPI spec entries for the management routes
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_openapi_spec_documents_webhook_routes():
    import yaml

    from pathlib import Path

    spec_path = Path(__file__).resolve().parents[3] / "docs" / "openapi.yaml"
    spec = yaml.safe_load(spec_path.read_text())
    for path in (
        "/api/auth/webhooks/",
        "/api/auth/webhooks/{endpoint_id}/",
        "/api/auth/webhooks/{endpoint_id}/rotate/",
        "/api/auth/webhooks/{endpoint_id}/deliveries/",
    ):
        assert path in spec["paths"], f"{path} missing from the spec"
        concrete = path.replace(
            "{endpoint_id}", "00000000-0000-0000-0000-000000000000"
        )
        assert resolve(concrete).func is not None
    assert "WebhookEndpoint" in spec["components"]["schemas"]
    assert "WebhookDelivery" in spec["components"]["schemas"]


# ---------------------------------------------------------------------------
# SSRF guard on registration and delivery (#312)
# ---------------------------------------------------------------------------


def _direct_endpoint(account, url):
    """An endpoint row written directly, bypassing registration
    validation - the state an endpoint registered before the guard
    existed, or before its DNS moved, is in at delivery time."""
    prefix, ciphertext, _ = WebhookEndpoint.generate_secret()
    return WebhookEndpoint.objects.create(
        account=account,
        url=url,
        events=list(EVENT_TYPES),
        secret_prefix=prefix,
        secret_encrypted=ciphertext,
    )


def _direct_delivery(endpoint):
    return WebhookDelivery.objects.create(
        endpoint=endpoint,
        event_type="document.sent",
        payload={"type": "document.sent"},
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "url",
    [
        "https://169.254.169.254/latest/meta-data/",  # cloud metadata
        "https://10.0.0.5/hook",  # private
        "https://192.168.1.10/hook",  # private
        "https://[::1]/hook",  # loopback
        "https://[::ffff:127.0.0.1]/hook",  # mapped loopback
    ],
)
def test_registration_refuses_non_public_addresses(url):
    account = _make_account()
    web = _web_client(account)
    with override_settings(URL_FETCH_ALLOW_PRIVATE=False):
        response = web.post(
            "/api/auth/webhooks/", {"url": url}, format="json"
        )
    assert response.status_code == 400
    assert not WebhookEndpoint.objects.filter(account=account).exists()


@pytest.mark.django_db
def test_registration_refuses_hostname_resolving_to_private(monkeypatch):
    import socket

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **kw: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 443))
        ],
    )
    account = _make_account()
    web = _web_client(account)
    with override_settings(URL_FETCH_ALLOW_PRIVATE=False):
        response = web.post(
            "/api/auth/webhooks/",
            {"url": "https://hooks.example.com/hook"},
            format="json",
        )
    assert response.status_code == 400


@pytest.mark.django_db
def test_registration_allows_unresolvable_host_but_delivery_refuses(
    monkeypatch,
):
    """An endpoint may register before its DNS propagates; delivery
    stays strict and records a generic failure without connecting."""
    import socket

    def boom(*a, **kw):
        raise socket.gaierror("name or service not known")

    monkeypatch.setattr(socket, "getaddrinfo", boom)
    account = _make_account()
    web = _web_client(account)
    with override_settings(URL_FETCH_ALLOW_PRIVATE=False):
        created = _create_endpoint(web, url="https://hooks.example.com/hook")
        endpoint = WebhookEndpoint.objects.get(pk=created["id"])
        delivery = _direct_delivery(endpoint)
        with mock.patch("apps.webhooks.delivery._open") as mock_open:
            assert attempt_delivery(delivery) is False
            assert mock_open.call_count == 0
    delivery.refresh_from_db()
    assert delivery.last_error == "receiver host could not be resolved"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "url",
    [
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.5/hook",
        "http://127.0.0.1:9000/hook",
    ],
)
def test_delivery_refuses_non_public_addresses(url):
    account = _make_account()
    endpoint = _direct_endpoint(account, url)
    delivery = _direct_delivery(endpoint)
    with override_settings(URL_FETCH_ALLOW_PRIVATE=False):
        with mock.patch("apps.webhooks.delivery._open") as mock_open:
            assert attempt_delivery(delivery) is False
            assert mock_open.call_count == 0
    delivery.refresh_from_db()
    assert (
        delivery.last_error
        == "receiver URL does not point to a public address"
    )
    assert "169.254" not in delivery.last_error
    assert "10.0.0.5" not in delivery.last_error


@pytest.mark.django_db
def test_delivery_refuses_redirect_to_private_address():
    """A 3xx answer is a recorded failure, never a second request
    to the redirect target."""
    import urllib.error

    account = _make_account()
    endpoint = _direct_endpoint(account, RECEIVER_URL)
    delivery = _direct_delivery(endpoint)
    redirect = urllib.error.HTTPError(
        RECEIVER_URL,
        302,
        "Found",
        {"Location": "http://169.254.169.254/latest/meta-data/"},
        None,
    )
    with mock.patch(
        "apps.webhooks.delivery._open", side_effect=redirect
    ) as mock_open:
        assert attempt_delivery(delivery) is False
        assert mock_open.call_count == 1
    delivery.refresh_from_db()
    assert delivery.last_status_code == 302
    assert "redirect" in delivery.last_error
    assert "169.254" not in delivery.last_error


def test_redirect_handler_never_builds_a_followup_request():
    from apps.webhooks.delivery import _NoRedirectHandler

    handler = _NoRedirectHandler()
    assert (
        handler.redirect_request(
            None,
            None,
            302,
            "Found",
            {},
            "http://169.254.169.254/latest/meta-data/",
        )
        is None
    )


@pytest.mark.django_db
def test_last_error_never_carries_raw_transport_detail():
    import urllib.error

    account = _make_account()
    endpoint = _direct_endpoint(account, RECEIVER_URL)
    delivery = _direct_delivery(endpoint)
    leaky = urllib.error.URLError(
        "[Errno 111] Connection refused to 10.0.0.5:2379 (internal)"
    )
    with mock.patch("apps.webhooks.delivery._open", side_effect=leaky):
        assert attempt_delivery(delivery) is False
    delivery.refresh_from_db()
    assert delivery.last_error == "connection to the receiver failed"
    assert "10.0.0.5" not in delivery.last_error
    assert "Errno" not in delivery.last_error


# ---------------------------------------------------------------------------
# Off-request first attempt (#315)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_emission_returns_before_first_attempt_and_thread_delivers():
    """With async delivery on, emission records the delivery and
    returns without attempting it; the scheduled thread performs
    the attempt. The thread is captured, not started, so the test
    controls when it runs."""
    account = _make_account()
    web = _web_client(account)
    _create_endpoint(web)
    doc = Document.objects.create(
        title="Async doc",
        sender_email=account.email,
        owner=account,
        original_filename="async.pdf",
        status=Document.Status.PENDING,
    )
    captured = {}

    class FakeThread:
        def __init__(self, target, args, daemon, name):
            captured["target"] = target
            captured["args"] = args
            captured["daemon"] = daemon

        def start(self):
            captured["started"] = True

    with override_settings(WEBHOOK_DELIVERY_ASYNC=True):
        with mock.patch(
            "apps.webhooks.events.threading.Thread", FakeThread
        ):
            deliveries = emit_event("document.sent", doc)
    assert len(deliveries) == 1
    assert captured["started"] is True
    assert captured["daemon"] is True
    delivery = deliveries[0]
    delivery.refresh_from_db()
    # Not attempted yet, but already due for the retry backstop.
    assert delivery.status == "pending"
    assert delivery.attempts == 0
    assert delivery.next_attempt_at is not None
    delay = (delivery.next_attempt_at - delivery.created_at).total_seconds()
    assert 55 <= delay <= 65
    # Running the captured thread target performs the attempt.
    captured["target"](*captured["args"])
    delivery.refresh_from_db()
    assert delivery.status == "delivered"
    assert delivery.attempts == 1
    assert delivery.next_attempt_at is None


@pytest.mark.django_db
def test_retry_command_picks_up_never_attempted_delivery():
    """A delivery whose first-attempt thread never ran (process
    exit) is picked up by the retry command once due."""
    account = _make_account()
    web = _web_client(account)
    _create_endpoint(web)
    doc = Document.objects.create(
        title="Backstop doc",
        sender_email=account.email,
        owner=account,
        original_filename="backstop.pdf",
        status=Document.Status.PENDING,
    )
    with override_settings(WEBHOOK_DELIVERY_ASYNC=True):
        with mock.patch("apps.webhooks.events.threading.Thread"):
            deliveries = emit_event("document.sent", doc)
    delivery = deliveries[0]
    # Not due yet: the command leaves it alone.
    with mock.patch("apps.webhooks.delivery._open") as mock_open:
        _mock_urlopen_ok(mock_open)
        call_command("process_webhook_retries")
        assert mock_open.call_count == 0
    WebhookDelivery.objects.filter(pk=delivery.pk).update(
        next_attempt_at=timezone.now() - timedelta(seconds=1)
    )
    with mock.patch("apps.webhooks.delivery._open") as mock_open:
        _mock_urlopen_ok(mock_open)
        call_command("process_webhook_retries")
        assert mock_open.call_count == 1
    delivery.refresh_from_db()
    assert delivery.status == "delivered"
    assert delivery.attempts == 1
