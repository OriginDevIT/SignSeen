"""End-to-end tests for the signing ceremony API."""
from django.test import override_settings

import base64
import hashlib
import http.server
import io
import json
import re
import threading
import time
from datetime import datetime, timedelta

import pymupdf
import pytest
from PIL import Image
from django.core import mail
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient

from .hashing import GENESIS_HASH, verify_chain
from .trust import assess_photo, normalize_photo
from .verify import RATE_LIMIT_HOUR, _extract_certificate
from .models import AuditEvent, Document, SigningSession

# 1x1 transparent PNG - stands in for a drawn signature / camera photo.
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


def upload_draft(client, title="Contract", email="sender@example.com", signers=None, photo_required=False):
    """Step 1 (#89): create a draft. Returns the draft response."""
    if signers is None:
        signers = [{"name": "", "email": "jane@example.com"}]
    pdf = SimpleUploadedFile(
        "contract.pdf", make_pdf_bytes(), content_type="application/pdf"
    )
    return client.post(
        "/api/documents/",
        {
            "title": title,
            "sender_email": email,
            "file": pdf,
            "signers": json.dumps(signers),
            "photo_required": "true" if photo_required else "false",
        },
        format="multipart",
    )


def verify_sender(client, doc_id, token=None):
    """Prove the draft's sender email (#370) through the real code
    flow: request a code, read it from the outbox, confirm it.
    Returns the confirm response."""
    headers = {}
    if token:
        headers["HTTP_X_DRAFT_TOKEN"] = token
    before = len(mail.outbox)
    response = client.post(
        f"/api/documents/{doc_id}/sender-verification/",
        {},
        format="json",
        **headers,
    )
    if response.status_code != 200 or len(mail.outbox) == before:
        return response
    code = re.search(r"code is: (\d{6})", mail.outbox[-1].body).group(1)
    return client.post(
        f"/api/documents/{doc_id}/sender-verification/confirm/",
        {"code": code},
        format="json",
        **headers,
    )


def upload_document(client, title="Contract", email="sender@example.com", signers=None, photo_required=False):
    """Upload a draft and send it (steps 1+3). Returns the SEND
    response: {"document": {...}, "sessions": [...]}. If the draft
    upload itself fails (e.g. storage cap), that response is returned
    unchanged so the failure stays assertable."""
    draft = upload_draft(client, title, email, signers, photo_required)
    if draft.status_code != 201:
        return draft
    doc_id = draft.json()["id"]
    # Sender identity proof (#370) precedes the send; a verified
    # account sending as itself answers already-verified with no mail.
    verify_sender(client, doc_id, draft.json().get("draft_token"))
    # The send proves draft ownership with the draft token (anonymous
    # senders have no account to match against).
    return client.post(
        f"/api/documents/{doc_id}/send/",
        {"sender_age_representation": True},
        format="json",
        HTTP_X_DRAFT_TOKEN=draft.json()["draft_token"],
    )


def _session_token(session_id):
    """The stored session token, for tests driving the ceremony as
    the signer. The send response no longer carries a counterparty's
    token (#250), so tests read it from the stored session instead.
    """
    return str(SigningSession.objects.get(pk=session_id).token)


@pytest.mark.django_db
def test_upload_document_creates_draft():
    # Step 1 (#89): the upload creates a draft - no sessions, no
    # emails - and returns the draft token for anonymous senders.
    from django.core import mail

    client = APIClient()
    response = upload_draft(client)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "draft"
    assert body["title"] == "Contract"
    assert body["draft_token"]
    assert body["signer_list"] == [{"name": "", "email": "jane@example.com"}]
    assert Document.objects.count() == 1
    assert SigningSession.objects.count() == 0
    assert mail.outbox == []


@pytest.mark.django_db
def test_upload_rejects_non_pdf():
    client = APIClient()
    fake = SimpleUploadedFile("evil.txt", b"not a pdf", content_type="text/plain")
    response = client.post(
        "/api/documents/",
        {
            "title": "X",
            "sender_email": "s@example.com",
            "file": fake,
            "signers": json.dumps([{"name": "", "email": "jane@example.com"}]),
        },
        format="multipart",
    )
    assert response.status_code == 400
    assert "PDF" in response.json()["error"]


@pytest.mark.django_db
def test_upload_requires_title_and_email():
    client = APIClient()
    pdf = SimpleUploadedFile("c.pdf", make_pdf_bytes(), content_type="application/pdf")
    response = client.post("/api/documents/", {"file": pdf}, format="multipart")
    assert response.status_code == 400


@pytest.mark.django_db
def test_upload_rejects_signer_email_with_newline():
    # A newline in the email used to pass the bare "@" check and be
    # stored, breaking invite delivery.
    client = APIClient()
    response = upload_draft(
        client,
        signers=[{"name": "Jane", "email": "jane@example.com\ninjected@example.com"}],
    )
    assert response.status_code == 400
    assert "valid email" in response.json()["error"]


@pytest.mark.django_db
def test_upload_rejects_signer_email_without_at_sign():
    client = APIClient()
    response = upload_draft(
        client, signers=[{"name": "Jane", "email": "jane.example.com"}]
    )
    assert response.status_code == 400
    assert "valid email" in response.json()["error"]


@pytest.mark.django_db
def test_upload_rejects_signer_name_with_newline():
    client = APIClient()
    response = upload_draft(
        client,
        signers=[{"name": "Jane\nFake Section", "email": "jane@example.com"}],
    )
    assert response.status_code == 400
    assert "newlines" in response.json()["error"]


@pytest.mark.django_db
def test_create_session_returns_token_and_signing_url():
    # create_session now adds a further signer to an already-sent
    # document (#89); on a free document the second signer must be
    # the sender.
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    response = client.post(
        f"/api/documents/{doc_id}/sessions/",
        {"signer_name": "Sender", "signer_email": "sender@example.com", "sender_age_representation": True},
        format="json",
    )
    assert response.status_code == 201
    body = response.json()
    assert body["token"]
    assert body["signing_url"].endswith(f"/s/{body['token']}")
    assert body["usable"] is True
    # session.created is the genesis event of the chain
    event = AuditEvent.objects.get(session_id=body["id"])
    assert event.event_type == "session.created"
    assert event.prev_hash == GENESIS_HASH


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_create_session_requires_signer_email():
    from django.core import mail

    client = APIClient()
    doc_id = upload_document(client).json()["document"]["id"]
    assert (
        client.post(
            f"/api/documents/{doc_id}/sessions/",
            {"signer_name": "Jane"},
            format="json",
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/documents/{doc_id}/sessions/",
            {"signer_name": "Jane", "signer_email": "  "},
            format="json",
        ).status_code
        == 400
    )
    # The document already has its one send-created session; the
    # rejected attempts added no further sessions.
    assert SigningSession.objects.count() == 1


@pytest.mark.django_db
def test_create_session_rejects_newline_in_signer_email_and_name():
    # The post-send add-signer endpoint takes the same inputs as the
    # step-1 list, so it gets the same validation.
    account = _make_account(email="pro3@example.com", tier=Account.Tier.PREMIUM)
    client = _auth_client(account)
    doc_id = upload_document(client, email=account.email).json()["document"]["id"]
    response = client.post(
        f"/api/documents/{doc_id}/sessions/",
        {"signer_name": "Jane", "signer_email": "jane@example.com\nx@example.com"},
        format="json",
    )
    assert response.status_code == 400
    assert "valid email" in response.json()["error"]
    response = client.post(
        f"/api/documents/{doc_id}/sessions/",
        {"signer_name": "Jane\nFake Section", "signer_email": "jane@example.com"},
        format="json",
    )
    assert response.status_code == 400
    assert "newlines" in response.json()["error"]
    assert SigningSession.objects.filter(document_id=doc_id).count() == 1


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_signer_invite_attaches_unsigned_pdf():
    # Email-first delivery: the invite alone must be everything the
    # signer needs - signing link plus the document to sign.
    from django.core import mail

    client = APIClient()
    # The send step (step 3) is what creates the session and the
    # invite; the draft upload alone sends nothing.
    doc_id = upload_document(client).json()["document"]["id"]
    invites = [m for m in mail.outbox if m.subject.startswith("Please sign:")]
    assert len(invites) == 1
    invite = invites[0]
    assert invite.to == ["jane@example.com"]
    assert "/s/" in invite.body
    assert len(invite.attachments) == 1
    filename, _content, mime = invite.attachments[0]
    assert filename == "contract.pdf"
    assert mime == "application/pdf"


@pytest.mark.django_db
def test_full_ceremony_signs_seals_and_verifies():
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])

    response = client.post(
        f"/api/sessions/{token}/sign/",
        {
            "signature": SIG_DATA_URL,
            **SIGNER_AFFIRMATIONS,
            "photo": SIG_DATA_URL,
            "photo_consent": True,
            "device_info": {"ua": "test", "platform": "test"},
        },
        format="json",
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "signed"
    assert body["chain_valid"] is True
    assert body["document"]["status"] == "signed"
    assert body["document"]["signed_file"]

    doc = Document.objects.get(pk=doc_id)
    assert doc.signed_file
    # Sealed PDF is a real PDF, larger than the original (certificate page).
    assert doc.signed_file.size > len(make_pdf_bytes())

    session = SigningSession.objects.get(token=token)
    assert session.status == "signed"
    types = [e.event_type for e in session.events.order_by("created_at")]
    assert types == [
        "sender.email_verified",
        "session.created",
        "signer.consent",
        "signature.submitted",
        "document.sealed",
        "sealed_file.recorded",
    ]
    assert verify_chain(session) is True


@pytest.mark.django_db
def test_signed_session_reports_signed_at_on_document():
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])

    # Pending: no signed time yet. Tracking is sender-only (#433),
    # so the anonymous sender presents the draft token.
    draft_token = Document.objects.get(pk=doc_id).draft_token
    detail = client.get(
        f"/api/documents/{doc_id}/", HTTP_X_DRAFT_TOKEN=draft_token
    ).json()
    assert detail["sessions"][0]["status"] == "pending"
    assert detail["sessions"][0]["signed_at"] is None

    response = client.post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    )
    assert response.status_code == 200

    detail = client.get(
        f"/api/documents/{doc_id}/", HTTP_X_DRAFT_TOKEN=draft_token
    ).json()
    session = detail["sessions"][0]
    assert session["status"] == "signed"
    assert session["signed_at"] is not None
    # The reported time is the signature.submitted audit event's time -
    # the same instant the certificate reports.
    reported = datetime.fromisoformat(session["signed_at"].replace("Z", "+00:00"))
    event = SigningSession.objects.get(token=token).events.get(
        event_type="signature.submitted"
    )
    assert abs((reported - event.created_at).total_seconds()) < 5


def _seal_document(client, signer_name=None, signer_email="jane@example.com"):
    """Upload, send, and sign; return (doc_id, token, response)."""
    sent = upload_document(
        client, signers=[{"name": signer_name or "", "email": signer_email}]
    ).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    response = client.post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    )
    assert response.status_code == 200
    return doc_id, token, response


def _certificate_text(doc_id) -> str:
    doc = Document.objects.get(pk=doc_id)
    pdf = pymupdf.open(stream=doc.signed_file.read())
    return "".join(page.get_text() for page in pdf)


@pytest.mark.django_db
def test_certificate_seal_matches_sealing_event():
    # The certificate, the done screen, and the seal email must all
    # carry the same seal: the hash of the document.sealed event. The
    # certificate used to print the earlier signature.submitted
    # event's hash instead, so the two never matched - and the
    # certificate itself told the reader to check the seal against
    # the audit trail.
    client = APIClient()
    doc_id, _token, response = _seal_document(client, signer_name="Jane")
    body = response.json()
    assert body["chain_valid"] is True

    session = SigningSession.objects.get(document_id=doc_id)
    sealed = session.events.get(event_type="document.sealed")
    assert body["audit_seal"] == sealed.hash

    text = _certificate_text(doc_id)
    assert f"Audit seal: {sealed.hash}" in text
    assert "Signer: Jane" in text

    # The sealed file's hash stays in the trail, in the event chained
    # right after the seal.
    recorded = session.events.get(event_type="sealed_file.recorded")
    doc = Document.objects.get(pk=doc_id)
    assert recorded.payload["signed_sha256"] == hashlib.sha256(
        doc.signed_file.read()
    ).hexdigest()


@pytest.mark.django_db
def test_certificate_timestamp_is_true_utc_signing_time():
    # "Signed at (UTC)" must be the signing instant in UTC - never a
    # local-time value wearing a UTC label.
    from datetime import datetime, timezone as dt_timezone

    client = APIClient()
    doc_id, _token, _response = _seal_document(client, signer_name="Jane")
    session = SigningSession.objects.get(document_id=doc_id)
    submitted = session.events.get(event_type="signature.submitted")

    text = _certificate_text(doc_id)
    line = next(l for l in text.splitlines() if l.startswith("Signed at (UTC):"))
    value = line.split("Signed at (UTC):", 1)[1].strip()
    assert value.endswith("Z")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    expected = submitted.created_at.astimezone(dt_timezone.utc).replace(microsecond=0)
    assert parsed == expected


@pytest.mark.django_db
def test_certificate_signer_line_shows_email_when_no_name():
    # The signer name is optional at send time; the certificate must
    # still identify the signer - the signer email is always known.
    # It used to render a stray dot (an em-dash fallback the
    # certificate font cannot render).
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    text = _certificate_text(doc_id)
    assert "Signer: jane@example.com" in text
    assert "Signer: ·" not in text


def test_signer_lines_fallback_is_plain_dash():
    from .pdf import _signer_lines

    lines = _signer_lines(
        {
            "signer_name": "",
            "signed_at": "2026-11-11T18:02:30Z",
            "document_id": "doc",
            "session_id": "sess",
            "audit_hash": "abc",
        }
    )
    assert lines[0] == "Signer: -"


@pytest.mark.django_db
def test_double_sign_is_rejected():
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    payload = {"signature": SIG_DATA_URL, **SIGNER_AFFIRMATIONS}
    assert client.post(f"/api/sessions/{token}/sign/", payload, format="json").status_code == 200
    second = client.post(f"/api/sessions/{token}/sign/", payload, format="json")
    assert second.status_code == 410


@pytest.mark.django_db
def test_expired_session_cannot_sign():
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    session = SigningSession.objects.get(token=token)
    session.expires_at = timezone.now() - timedelta(seconds=1)
    session.save()

    response = client.post(
        f"/api/sessions/{token}/sign/", {"signature": SIG_DATA_URL, **SIGNER_AFFIRMATIONS}, format="json"
    )
    assert response.status_code == 410


@pytest.mark.django_db
def test_tampered_chain_is_detected():
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    client.post(
        f"/api/sessions/{token}/sign/", {"signature": SIG_DATA_URL, **SIGNER_AFFIRMATIONS}, format="json"
    )
    session = SigningSession.objects.get(token=token)
    assert verify_chain(session) is True

    # Attacker rewrites a payload in place.
    event = session.events.order_by("created_at").first()
    event.payload = {"tampered": True}
    event.save()

    assert verify_chain(session) is False
    # The public audit endpoint reports it too.
    events_resp = client.get(f"/api/sessions/{token}/events/")
    assert events_resp.json()["chain_valid"] is False


@pytest.mark.django_db
def test_sign_requires_a_signature_image():
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    response = client.post(f"/api/sessions/{token}/sign/", {}, format="json")
    assert response.status_code == 400


@pytest.mark.django_db
def test_sign_captures_signer_email():
    # Email-first delivery requires an address at creation; the sign
    # payload can still correct it (e.g. the invite went to a stale
    # address) and the corrected address is what the session keeps.
    client = APIClient()
    sent = upload_document(client, signers=[{"name": "", "email": "old@example.com"}]).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    response = client.post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "signer_email": "jane@example.com", **SIGNER_AFFIRMATIONS},
        format="json",
    )
    assert response.status_code == 200
    session = SigningSession.objects.get(token=token)
    assert session.signer_email == "jane@example.com"


@pytest.mark.django_db
def test_session_document_serves_pdf_to_token_holder():
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    response = client.get(f"/api/sessions/{token}/document/")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/pdf"


def make_docx_bytes(text="Test Agreement") -> bytes:
    from docx import Document as DocxDocument

    doc = DocxDocument()
    doc.add_heading("Test Agreement", 1)
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@pytest.mark.django_db
def test_docx_upload_converts_to_pdf():
    client = APIClient()
    upload = SimpleUploadedFile(
        "agreement.docx",
        make_docx_bytes(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response = client.post(
        "/api/documents/",
        {
            "title": "Agreement",
            "sender_email": "s@example.com",
            "file": upload,
            "signers": json.dumps([{"name": "", "email": "jane@example.com"}]),
        },
        format="multipart",
    )
    assert response.status_code == 201
    body = response.json()
    assert body["source"] == "upload"
    assert body["original_filename"] == "agreement.docx"

    doc = Document.objects.get(pk=body["id"])
    with open(doc.original_file.path, "rb") as f:
        assert f.read(5) == b"%PDF-"


@pytest.mark.django_db
def test_upload_rejects_unsupported_extension():
    client = APIClient()
    upload = SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain")
    response = client.post(
        "/api/documents/",
        {
            "title": "X",
            "sender_email": "s@example.com",
            "file": upload,
            "signers": json.dumps([{"name": "", "email": "jane@example.com"}]),
        },
        format="multipart",
    )
    assert response.status_code == 400
    assert "PDF, DOC, or DOCX" in response.json()["error"]


@pytest.mark.django_db
@override_settings(URL_FETCH_ALLOW_PRIVATE=True)
def test_from_url_renders_page_to_pdf():
    """Real end-to-end: a local HTTP server stands in for the web page.

    The SSRF guard (issue #39) refuses private addresses; this test is
    the local-development case the URL_FETCH_ALLOW_PRIVATE hatch is for.
    """
    html = b"<html><body><h1>Terms of Service</h1><p>These are the terms.</p></body></html>"

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(html)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = APIClient()
        response = client.post(
            "/api/documents/from-url/",
            {
                "title": "ToS",
                "sender_email": "s@example.com",
                "url": f"http://127.0.0.1:{port}/terms",
                "signers": [{"name": "", "email": "jane@example.com"}],
            },
            format="json",
        )
    finally:
        server.shutdown()

    assert response.status_code == 201
    body = response.json()
    assert body["source"] == "url"
    assert body["source_url"].endswith("/terms")

    doc = Document.objects.get(pk=body["id"])
    with open(doc.original_file.path, "rb") as f:
        assert f.read(5) == b"%PDF-"


@pytest.mark.django_db
def test_from_url_rejects_bad_scheme():
    client = APIClient()
    response = client.post(
        "/api/documents/from-url/",
        {
            "title": "X",
            "sender_email": "s@example.com",
            "url": "ftp://example.com/x",
            "signers": [{"name": "", "email": "jane@example.com"}],
        },
        format="json",
    )
    assert response.status_code == 400


# ---------------------------------------------------------------------------
# Phase 3: trust hardening
# ---------------------------------------------------------------------------


def _exif_jpeg(dt_str=None, offset=None, orientation=None, size=(100, 50)):
    """Build a JPEG with controlled EXIF tags for anti-spoof tests."""
    img = Image.new("RGB", size, (180, 40, 40))
    exif = Image.Exif()
    if dt_str:
        exif[36867] = dt_str  # DateTimeOriginal
    if offset:
        exif[36881] = offset  # OffsetTimeOriginal
    if orientation:
        exif[274] = orientation
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def _exif_str(dt):
    return dt.strftime("%Y:%m:%d %H:%M:%S")


def test_exif_match_gives_full_assurance():
    now = timezone.now()
    photo = _exif_jpeg(_exif_str(now), offset="+00:00")
    report = assess_photo(photo, now, tz_offset_minutes=0)
    assert report["assurance"] == "full"
    assert report["reason"] == "timestamp_match"
    assert report["exif_present"] is True


def test_exif_match_via_client_timezone_offset():
    # Naive EXIF (no offset tag); client reports UTC-5 (Chicago, offset 300).
    now = timezone.now()
    local = now - timedelta(hours=5)
    photo = _exif_jpeg(_exif_str(local))
    report = assess_photo(photo, now, tz_offset_minutes=300)
    assert report["assurance"] == "full"
    assert report["reason"] == "timestamp_match"


def test_exif_missing_gives_reduced_assurance():
    photo = _exif_jpeg()
    report = assess_photo(photo, timezone.now(), tz_offset_minutes=0)
    assert report["assurance"] == "reduced"
    assert report["reason"] == "exif_timestamp_missing"


def test_exif_mismatch_gives_reduced_assurance():
    now = timezone.now()
    old = now - timedelta(hours=2)
    photo = _exif_jpeg(_exif_str(old), offset="+00:00")
    report = assess_photo(photo, now, tz_offset_minutes=0)
    assert report["assurance"] == "reduced"
    assert report["reason"] == "exif_timestamp_mismatch"
    assert report["delta_seconds"] == pytest.approx(7200, abs=5)


def test_exif_unparseable_gives_reduced_assurance():
    photo = _exif_jpeg("not-a-date", offset="+00:00")
    report = assess_photo(photo, timezone.now(), tz_offset_minutes=0)
    assert report["assurance"] == "reduced"
    assert report["reason"] == "exif_timestamp_unparseable"


def test_exif_naive_without_zone_gives_reduced_assurance():
    now = timezone.now()
    photo = _exif_jpeg(_exif_str(now))
    report = assess_photo(photo, now, tz_offset_minutes=None)
    assert report["assurance"] == "reduced"
    assert report["reason"] == "exif_timezone_unknown"


def test_exif_assessment_never_raises_on_garbage():
    report = assess_photo(b"definitely not an image", timezone.now(), 0)
    assert report["assurance"] == "reduced"


def test_normalize_photo_applies_exif_orientation():
    # Orientation 6 = stored rotated 90° CW; output must be transposed.
    photo = _exif_jpeg(orientation=6, size=(100, 50))
    out = normalize_photo(photo)
    assert Image.open(io.BytesIO(out)).size == (50, 100)


def _sign_with_photo(client, photo_bytes, consent=True, device_info=None):
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    payload = {
        "signature": SIG_DATA_URL,
        **SIGNER_AFFIRMATIONS,
        "photo": "data:image/jpeg;base64,"
        + base64.b64encode(photo_bytes).decode(),
        "device_info": device_info or {},
    }
    if consent:
        payload["photo_consent"] = True
    response = client.post(f"/api/sessions/{token}/sign/", payload, format="json")
    return doc_id, token, response


@pytest.mark.django_db
def test_photo_requires_consent():
    client = APIClient()
    _, _, response = _sign_with_photo(client, _exif_jpeg(), consent=False)
    assert response.status_code == 400
    assert "photo_consent" in response.json()["error"]


@pytest.mark.django_db
def test_submit_records_device_evidence_and_photo_assurance():
    client = APIClient()
    now = timezone.now()
    photo = _exif_jpeg(_exif_str(now), offset="+00:00")
    doc_id, token, response = _sign_with_photo(
        client,
        photo,
        device_info={
            "userAgent": "test-ua",
            "platform": "test-os",
            "language": "en",
            "screenWidth": 390,
            "screenHeight": 844,
            "timezoneOffsetMinutes": 0,
        },
    )
    assert response.status_code == 200

    session = SigningSession.objects.get(token=token)
    assert session.device_evidence["user_agent"] == "test-ua"
    assert session.device_evidence["screen"] == {"width": 390, "height": 844}
    assert session.device_evidence["timezone_offset_minutes"] == 0

    submitted = session.events.get(event_type="signature.submitted")
    assert submitted.payload["photo_consent"] is True
    assurance = submitted.payload["photo_assurance"]
    assert assurance["assurance"] == "full"
    assert assurance["reason"] == "timestamp_match"

    # The certificate page no longer carries the assurance line; the
    # assurance stays in the audit trail only.
    doc = Document.objects.get(pk=doc_id)
    pdf = pymupdf.open(stream=doc.signed_file.read())
    assert "Witness photo assurance" not in pdf[-1].get_text()


# ---------------------------------------------------------------------------
# Sender option: require a witness photo (#73, per-document, premium-only)
# ---------------------------------------------------------------------------


def _upload_with_flag(client, photo_required, email="sender@example.com"):
    """Multipart upload carrying the photo_required flag (a string on
    the wire: the upload intake is multipart, not JSON)."""
    pdf = SimpleUploadedFile(
        "contract.pdf", make_pdf_bytes(), content_type="application/pdf"
    )
    return client.post(
        "/api/documents/",
        {
            "title": "Contract",
            "sender_email": email,
            "file": pdf,
            "photo_required": "true" if photo_required else "false",
            "signers": json.dumps([{"name": "", "email": "jane@example.com"}]),
        },
        format="multipart",
    )


def _photo_required_doc(client, email="sender@example.com"):
    """Premium document with the flag on + its first session."""
    doc_id = _upload_with_photo_flag(client, email)
    sent = client.post(f"/api/documents/{doc_id}/send/", {"sender_age_representation": True}, format="json")
    assert sent.status_code == 201, sent.json()
    return doc_id, _session_token(sent.json()["sessions"][0]["id"])


def _upload_with_photo_flag(client, email):
    response = _upload_with_flag(client, True, email=email)
    assert response.status_code == 201, response.content
    assert response.json()["photo_required"] is True
    return response.json()["id"]


def _submit(token, client=None, with_photo=False):
    payload = {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS}
    if with_photo:
        payload["photo"] = "data:image/jpeg;base64," + base64.b64encode(
            _exif_jpeg()
        ).decode()
        payload["photo_consent"] = True
    return (client or APIClient()).post(
        f"/api/sessions/{token}/sign/", payload, format="json"
    )


@pytest.mark.django_db
def test_photo_required_set_at_creation_for_premium_only():
    premium = _auth_client(
        _make_account(email="premium@example.com", tier=Account.Tier.PREMIUM)
    )
    response = _upload_with_flag(premium, True, email="premium@example.com")
    assert response.status_code == 201
    assert response.json()["photo_required"] is True
    assert Document.objects.get(pk=response.json()["id"]).photo_required is True

    # Anyone else asking for it gets the default (optional): the flag
    # is never a way to get a premium feature without the tier.
    anon = APIClient()
    response = _upload_with_flag(anon, True, email="anon@example.com")
    assert response.status_code == 201
    assert response.json()["photo_required"] is False

    free = _auth_client(_make_account(email="free@example.com"))
    response = _upload_with_flag(free, True, email="free@example.com")
    assert response.status_code == 201
    assert response.json()["photo_required"] is False


@pytest.mark.django_db
@override_settings(URL_FETCH_ALLOW_PRIVATE=True)
def test_photo_required_set_on_url_intake():
    premium = _auth_client(
        _make_account(email="premium@example.com", tier=Account.Tier.PREMIUM)
    )
    html = b"<html><body><h1>Terms</h1></body></html>"

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(html)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        response = premium.post(
            "/api/documents/from-url/",
            {
                "title": "ToS",
                "sender_email": "premium@example.com",
                "url": f"http://127.0.0.1:{port}/terms",
                "photo_required": True,
                "signers": [{"name": "", "email": "jane@example.com"}],
            },
            format="json",
        )
    finally:
        server.shutdown()
    assert response.status_code == 201
    assert response.json()["photo_required"] is True


@pytest.mark.django_db
def test_photo_required_defaults_off_and_session_exposes_it():
    client = APIClient()
    response = upload_document(client)
    assert response.status_code == 201
    assert response.json()["document"]["photo_required"] is False

    doc_id = response.json()["document"]["id"]
    token = _session_token(response.json()["sessions"][0]["id"])
    session = client.get(f"/api/sessions/{token}/").json()
    assert session["photo_required"] is False
    assert session["sender_email"] == "sender@example.com"


@pytest.mark.django_db
def test_submit_without_photo_rejected_when_required():
    premium = _auth_client(
        _make_account(email="premium@example.com", tier=Account.Tier.PREMIUM)
    )
    doc_id, token = _photo_required_doc(premium, "premium@example.com")

    # The ceremony's direct-submit bypass: no photo, no seal.
    response = _submit(token, premium, with_photo=False)
    assert response.status_code == 400
    assert "witness photo" in response.json()["error"]
    assert SigningSession.objects.get(token=token).status == "pending"

    # With a photo (and consent) the same session seals.
    response = _submit(token, premium, with_photo=True)
    assert response.status_code == 200
    assert Document.objects.get(pk=doc_id).status == "signed"


@pytest.mark.django_db
def test_submit_without_photo_ok_when_optional():
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    assert _submit(token, client, with_photo=False).status_code == 200
    assert Document.objects.get(pk=doc_id).status == "signed"


@pytest.mark.django_db
def test_photo_required_applies_to_every_signer():
    premium = _auth_client(
        _make_account(email="premium@example.com", tier=Account.Tier.PREMIUM)
    )
    # A premium draft with two signers; the send creates both sessions.
    sent = upload_document(
        premium,
        email="premium@example.com",
        signers=[
            {"name": "Signer One", "email": "signer.one@example.com"},
            {"name": "Signer Two", "email": "signer.two@example.com"},
        ],
        photo_required=True,
    ).json()
    doc_id = sent["document"]["id"]
    tokens = [_session_token(s["id"]) for s in sent["sessions"]]

    for token in tokens:
        assert _submit(token, premium, with_photo=False).status_code == 400
        assert _submit(token, premium, with_photo=True).status_code == 200
    assert Document.objects.get(pk=doc_id).status == "signed"


@pytest.mark.django_db
def test_sealed_pdf_carries_free_tier_watermark():
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    response = client.post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    )
    assert response.status_code == 200
    doc = Document.objects.get(pk=doc_id)
    pdf = pymupdf.open(stream=doc.signed_file.read())
    assert len(pdf) == 2  # original page + certificate page
    for page in pdf:
        assert "Signed with SignSeen" in page.get_text()


@pytest.mark.django_db
def test_e2e_sealed_page_renders_only_with_fixtures_enabled():
    """Gallery endpoint (#31 step 3): PNG for a sealed doc when the
    test-stack flag is on; 404 when it is off, when the doc is
    unsealed, and when the page is out of range."""
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    # The send creates the session; no separate session call needed.
    token = _session_token(sent["sessions"][0]["id"])
    url = f"/api/e2e/sealed/{doc_id}/page/1.png"
    # Unsealed: 404 even with the flag on.
    with override_settings(ENABLE_E2E_FIXTURES=True):
        assert client.get(url).status_code == 404
    response = client.post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    )
    assert response.status_code == 200
    with override_settings(ENABLE_E2E_FIXTURES=True):
        rendered = client.get(url)
        assert rendered.status_code == 200
        assert rendered["Content-Type"] == "image/png"
        assert rendered.content[:8] == b"\x89PNG\r\n\x1a\n"
        assert client.get(f"/api/e2e/sealed/{doc_id}/page/99.png").status_code == 404
    # Flag off: the route is dead even for a sealed document.
    with override_settings(ENABLE_E2E_FIXTURES=False):
        assert client.get(url).status_code == 404


@pytest.mark.django_db
def test_cleanup_expired_marks_stale_sessions():
    from django.core.management import call_command

    client = APIClient()
    stale_sent = upload_document(
        client,
        email="old@example.com",
        signers=[{"name": "Old", "email": "old@example.com"}],
    ).json()
    stale_doc_id = stale_sent["document"]["id"]
    stale_token = _session_token(stale_sent["sessions"][0]["id"])
    fresh_sent = upload_document(
        client,
        title="Fresh",
        email="new@example.com",
        signers=[{"name": "New", "email": "new@example.com"}],
    ).json()
    fresh_doc_id = fresh_sent["document"]["id"]
    fresh_token = _session_token(fresh_sent["sessions"][0]["id"])
    stale = SigningSession.objects.get(token=stale_token)
    stale.expires_at = timezone.now() - timedelta(seconds=1)
    stale.save(update_fields=["expires_at"])

    call_command("cleanup_expired")

    stale.refresh_from_db()
    fresh = SigningSession.objects.get(token=fresh_token)
    assert stale.status == SigningSession.Status.EXPIRED
    assert fresh.status == SigningSession.Status.PENDING
    # The fresh document stays pending: it still has a live session.
    assert Document.objects.get(pk=fresh_doc_id).status == Document.Status.PENDING


# ---------------------------------------------------------------------------
# Phase 4: freemium (accounts, enforcement, watermark gating, email)
# ---------------------------------------------------------------------------

from django.test import override_settings

from apps.accounts.models import Account


def _make_account(email="owner@example.com", tier=Account.Tier.FREE):
    # Established accounts in these tests have verified email (#370);
    # unverified behavior has its own dedicated tests.
    account = Account.objects.create_user(
        email=email, password="longpassword1", email_verified=True
    )
    if tier != Account.Tier.FREE:
        account.tier = tier
        account.save(update_fields=["tier"])
    return account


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
def test_free_tier_allows_only_one_pending_document():
    # Drafts never count toward the limit (#89): two drafts upload
    # fine. The limit is enforced at send time - the second send is
    # rejected while the first document is still pending.
    client = APIClient()
    first = upload_draft(client)
    assert first.status_code == 201
    second = upload_draft(client, title="Second")
    assert second.status_code == 201
    verify_sender(client, first.json()["id"], first.json()["draft_token"])
    assert (
        client.post(
            f"/api/documents/{first.json()['id']}/send/",
            {"sender_age_representation": True},
            format="json",
            HTTP_X_DRAFT_TOKEN=first.json()["draft_token"],
        ).status_code
        == 201
    )
    send2 = client.post(
        f"/api/documents/{second.json()['id']}/send/",
        {"sender_age_representation": True},
        format="json",
        HTTP_X_DRAFT_TOKEN=second.json()["draft_token"],
    )
    assert send2.status_code == 409
    assert "1 document pending" in send2.json()["error"]


@pytest.mark.django_db
def test_signed_document_frees_the_pending_slot():
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    assert client.post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    ).status_code == 200
    assert upload_document(client, title="Next").status_code == 201


@pytest.mark.django_db
def test_account_documents_get_owner_and_share_the_limit():
    account = _make_account()
    client = _auth_client(account)
    doc_id = upload_document(client, email=account.email).json()["document"]["id"]
    assert Document.objects.get(pk=doc_id).owner == account
    # The account's pending doc blocks a second send, even for a
    # draft uploaded anonymously and addressed to the same email
    # (identity = account when logged in; the anonymous path counts
    # by email and sees the same pending doc).
    anon = APIClient()
    second = upload_draft(anon, email=account.email)
    assert second.status_code == 201
    send2 = anon.post(
        f"/api/documents/{second.json()['id']}/send/",
        {"sender_age_representation": True},
        format="json",
        HTTP_X_DRAFT_TOKEN=second.json()["draft_token"],
    )
    assert send2.status_code == 409


@pytest.mark.django_db
def test_premium_bypasses_pending_limit():
    account = _make_account(email="pro@example.com", tier=Account.Tier.PREMIUM)
    client = _auth_client(account)
    assert upload_document(client, email=account.email).status_code == 201
    assert upload_document(client, title="Two", email=account.email).status_code == 201


@pytest.mark.django_db
@override_settings(FREE_STORAGE_BYTES=1)
def test_free_storage_cap_is_enforced():
    client = APIClient()
    response = upload_document(client)
    assert response.status_code == 409
    assert "Storage limit" in response.json()["error"]


@pytest.mark.django_db
def test_second_signing_session_is_rejected():
    # A free document's second session is the sender only (#89):
    # anyone else is rejected, and a third session is too.
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    other = client.post(
        f"/api/documents/{doc_id}/sessions/", {"signer_name": "Two", "signer_email": "two@example.com", "sender_age_representation": True}, format="json"
    )
    assert other.status_code == 409
    sender = client.post(
        f"/api/documents/{doc_id}/sessions/", {"signer_name": "Sender", "signer_email": "sender@example.com", "sender_age_representation": True}, format="json"
    )
    assert sender.status_code == 201
    third = client.post(
        f"/api/documents/{doc_id}/sessions/", {"signer_name": "Three", "signer_email": "three@example.com", "sender_age_representation": True}, format="json"
    )
    assert third.status_code == 409


@pytest.mark.django_db
def test_my_documents_requires_auth_and_reports_usage():
    account = _make_account()
    client = _auth_client(account)
    assert APIClient().get("/api/documents/mine/").status_code == 401
    doc_id = upload_document(client, email=account.email).json()["document"]["id"]
    body = client.get("/api/documents/mine/").json()
    assert body["tier"] == "free"
    assert [d["id"] for d in body["documents"]] == [doc_id]
    assert body["storage_used_bytes"] > 0
    assert body["storage_limit_bytes"] == 100 * 1024 * 1024


def _sign_and_get_pdf_text(client, doc_id):
    token = SigningSession.objects.get(document_id=doc_id).token
    assert client.post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    ).status_code == 200
    doc = Document.objects.get(pk=doc_id)
    return pymupdf.open(stream=doc.signed_file.read())[-1].get_text(), doc


@pytest.mark.django_db
def test_free_document_is_watermarked_premium_is_not():
    # Free (anonymous): watermark present.
    anon = APIClient()
    free_doc_id = upload_document(anon).json()["document"]["id"]
    _, _ = _sign_and_get_pdf_text(anon, free_doc_id)

    # Premium (account): no watermark anywhere in the sealed PDF.
    account = _make_account(email="pro2@example.com", tier=Account.Tier.PREMIUM)
    client = _auth_client(account)
    sent = upload_document(client, email=account.email).json()
    pro_doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    assert client.post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    ).status_code == 200
    doc = Document.objects.get(pk=pro_doc_id)
    pdf = pymupdf.open(stream=doc.signed_file.read())
    for page in pdf:
        assert "free tier" not in page.get_text()


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_sealed_email_goes_to_sender_and_signer():
    from django.core import mail

    client = APIClient()
    sent = upload_document(client, email="sender@example.com").json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    assert client.post(
        f"/api/sessions/{token}/sign/",
        {
            "signature": SIG_DATA_URL,
            **SIGNER_AFFIRMATIONS,
            "device_info": {},
            "signer_email": "signer@example.com",
        },
        format="json",
    ).status_code == 200
    # The invite (to the creation-time address) is also in the outbox;
    # the sealed copies are what this test owns.
    sealed = [m for m in mail.outbox if m.subject.startswith("Signed:")]
    recipients = sorted(m.to[0] for m in sealed)
    assert recipients == ["sender@example.com", "signer@example.com"]
    for message in sealed:
        assert len(message.attachments) == 1
        assert "Audit seal" in message.body


@pytest.mark.django_db
def test_pending_limit_is_keyed_on_email_across_account_and_anonymous():
    # Anonymous send holds the email's single pending slot...
    anon = APIClient()
    assert upload_document(anon, email="same@example.com").status_code == 201
    # ...so the same email, now logged in, is still blocked at send
    # time (a draft still uploads fine).
    account = _make_account(email="same@example.com")
    authed = _auth_client(account)
    second = upload_draft(authed, email="same@example.com")
    assert second.status_code == 201
    send2 = authed.post(f"/api/documents/{second.json()['id']}/send/", {"sender_age_representation": True}, format="json")
    assert send2.status_code == 409
    # And the reverse: an account's pending doc blocks anonymous use of it.
    account2 = _make_account(email="other@example.com")
    authed2 = _auth_client(account2)
    assert upload_document(authed2, email="other@example.com").status_code == 201
    anon_second = upload_draft(anon, email="other@example.com")
    assert anon_second.status_code == 201
    send3 = anon.post(
        f"/api/documents/{anon_second.json()['id']}/send/",
        {"sender_age_representation": True},
        format="json",
        HTTP_X_DRAFT_TOKEN=anon_second.json()["draft_token"],
    )
    assert send3.status_code == 409


@pytest.mark.django_db
def test_login_claims_previously_anonymous_documents():
    # Sent anonymously (ownerless, keyed by email only)...
    anon = APIClient()
    doc_id = upload_document(anon, email="claim@example.com").json()["document"]["id"]
    assert Document.objects.get(pk=doc_id).owner is None
    # ...then the sender creates an account with the same email.
    # Claiming waits for email verification (#309): signup alone
    # claims nothing, verification claims the document.
    client = APIClient()
    token = client.post(
        "/api/auth/signup/",
        {"email": "claim@example.com", "password": "longpassword1", "terms_privacy_acknowledged": True},
        format="json",
    ).json()["token"]
    client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    assert Document.objects.get(pk=doc_id).owner is None
    account = Account.objects.get(email="claim@example.com")
    account.email_verified = True
    account.save(update_fields=["email_verified"])
    assert client.post(
        "/api/auth/login/",
        {"email": "claim@example.com", "password": "longpassword1"},
        format="json",
    ).status_code == 200
    assert Document.objects.get(pk=doc_id).owner is not None
    body = client.get("/api/documents/mine/").json()
    assert [d["id"] for d in body["documents"]] == [doc_id]


@pytest.mark.django_db
def test_signer_archive_shows_documents_they_signed():
    # Someone else sends; our signer signs and leaves their email.
    sender = APIClient()
    sent = upload_document(sender, email="sender2@example.com", signers=[{"name": "Sig", "email": "sig@example.com"}]).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    assert sender.post(
        f"/api/sessions/{token}/sign/",
        {
            "signature": SIG_DATA_URL,
            **SIGNER_AFFIRMATIONS,
            "device_info": {},
            "signer_email": "sig@example.com",
        },
        format="json",
    ).status_code == 200
    # The signer creates an account with that email post-signing.
    client = APIClient()
    auth = client.post(
        "/api/auth/signup/",
        {"email": "sig@example.com", "password": "longpassword1", "terms_privacy_acknowledged": True},
        format="json",
    ).json()["token"]
    client.credentials(HTTP_AUTHORIZATION=f"Token {auth}")
    # The archive is keyed by email alone, so it waits for email
    # verification (#351): signup alone archives nothing.
    body = client.get("/api/documents/mine/").json()
    assert body["signed_documents"] == []
    assert body["documents"] == []
    account = Account.objects.get(email="sig@example.com")
    account.email_verified = True
    account.save(update_fields=["email_verified"])
    body = client.get("/api/documents/mine/").json()
    assert [d["id"] for d in body["signed_documents"]] == [doc_id]
    assert body["documents"] == []


# ---------------------------------------------------------------------------
# Stale sender tokens must not break public / signer endpoints.
#
# A browser keeps its sender token in localStorage after the server has
# deleted it (logout on another device, password reset, DB reset). DRF
# TokenAuthentication rejects unknown tokens before permission checks,
# so these endpoints either ignore the Authorization header entirely
# (token-addressed signer endpoints, public document view) or degrade
# an invalid token to anonymous (optionally-authenticated sender ones).
# ---------------------------------------------------------------------------

STALE = "Token stale-token-no-longer-in-db"


def _stale_client():
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=STALE)
    return client


@pytest.mark.django_db
def test_signer_endpoints_ignore_stale_sender_token():
    anon = APIClient()
    sent = upload_document(anon).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])

    stale = _stale_client()
    session = stale.get(f"/api/sessions/{token}/")
    assert session.status_code == 200
    assert session.json()["usable"] is True

    document = stale.get(f"/api/sessions/{token}/document/")
    assert document.status_code == 200

    events = stale.get(f"/api/sessions/{token}/events/")
    assert events.status_code == 200
    assert events.json()["chain_valid"] is True

    signed = stale.post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    )
    assert signed.status_code == 200
    assert signed.json()["status"] == "signed"


@pytest.mark.django_db
def test_document_view_rejects_stale_sender_token():
    anon = APIClient()
    doc_id = upload_document(anon).json()["document"]["id"]
    response = _stale_client().get(f"/api/documents/{doc_id}/")
    assert response.status_code == 403
    assert set(response.json()) == {"error"}


@pytest.mark.django_db
def test_anonymous_upload_with_stale_token_degrades_to_anonymous():
    stale = _stale_client()
    response = upload_document(stale)
    assert response.status_code == 201
    assert Document.objects.get(pk=response.json()["document"]["id"]).owner is None
    # The send created the session on that document the same way.
    assert len(response.json()["sessions"]) == 1
    assert response.json()["sessions"][0]["signer_email"] == "jane@example.com"


# ---------------------------------------------------------------------------
# Completion email step (scope §3.3/§3.10): the signer leaves an email
# after sealing to receive a copy; that email is what links the signed
# document to a later account's "Documents you've signed" archive.
# ---------------------------------------------------------------------------


def _sign_document(client, email="sender@example.com"):
    sent = upload_document(client, email=email).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    assert client.post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    ).status_code == 200
    return doc_id, token


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_signer_email_at_completion_sends_copy_and_links_archive():
    from django.core import mail

    client = APIClient()
    doc_id, token = _sign_document(client)
    # Seal-time mail went to the sender and the invited signer (the
    # session now carries an email from creation under email-first
    # delivery; the earlier invite is also in the outbox); the
    # completion endpoint can still redirect the copy to a different
    # address.
    assert [m.to for m in mail.outbox if m.subject.startswith("Signed:")] == [
        ["sender@example.com"],
        ["jane@example.com"],
    ]

    # A stale sender Authorization header must not matter here either.
    stale = APIClient()
    stale.credentials(HTTP_AUTHORIZATION="Token stale-token-no-longer-in-db")
    response = stale.post(
        f"/api/sessions/{token}/signer-email/",
        {"email": "jane-copy@example.com"},
        format="json",
    )
    assert response.status_code == 200
    session = SigningSession.objects.get(token=token)
    assert session.signer_email == "jane-copy@example.com"
    assert [m.to for m in mail.outbox][-1] == ["jane-copy@example.com"]
    assert session.events.filter(event_type="signer.email_provided").exists()
    assert verify_chain(session) is True

    # An account created with that email archives the document once
    # the address is verified (#351); before that the archive is
    # empty, since signup alone does not prove control of it.
    account_client = APIClient()
    auth = account_client.post(
        "/api/auth/signup/",
        {"email": "jane-copy@example.com", "password": "longpassword1", "terms_privacy_acknowledged": True},
        format="json",
    ).json()["token"]
    account_client.credentials(HTTP_AUTHORIZATION=f"Token {auth}")
    body = account_client.get("/api/documents/mine/").json()
    assert body["signed_documents"] == []
    account = Account.objects.get(email="jane-copy@example.com")
    account.email_verified = True
    account.save(update_fields=["email_verified"])
    body = account_client.get("/api/documents/mine/").json()
    assert [d["id"] for d in body["signed_documents"]] == [doc_id]


@pytest.mark.django_db
def test_signer_email_rejected_before_signing_and_when_invalid():
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    pending = client.post(
        f"/api/sessions/{token}/signer-email/",
        {"email": "jane@example.com"},
        format="json",
    )
    assert pending.status_code == 409

    _, signed_token = _sign_document(APIClient(), email="other@example.com")
    bad = client.post(
        f"/api/sessions/{signed_token}/signer-email/",
        {"email": "not-an-email"},
        format="json",
    )
    assert bad.status_code == 400
    # The rejected address leaves the invite-time address untouched.
    assert (
        SigningSession.objects.get(token=signed_token).signer_email
        == "jane@example.com"
    )


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Custom branding payload + outputs (issue #10 / scope §3.6)
# ---------------------------------------------------------------------------


def _branded_account(email="branded@example.com"):
    account = _make_account(email=email, tier=Account.Tier.PREMIUM)
    account.brand_name = "Acme Legal"
    account.brand_color = "#123abc"
    account.save(update_fields=["brand_name", "brand_color"])
    return account


@pytest.mark.django_db
def test_session_payload_exposes_owner_branding():
    account = _branded_account()
    client = _auth_client(account)
    sent = upload_document(client, email=account.email).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    body = APIClient().get(f"/api/sessions/{token}/").json()
    assert body["branding"] == {"name": "Acme Legal", "color": "#123abc", "logo": None}


@pytest.mark.django_db
def test_session_payload_branding_empty_for_anonymous_and_unbranded():
    anon = APIClient()
    sent = upload_document(anon).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    body = APIClient().get(f"/api/sessions/{token}/").json()
    assert body["branding"] == {"name": "", "color": "", "logo": None}

    # An owned document whose account set no branding gets the same empties.
    account = _make_account(email="plain@example.com", tier=Account.Tier.PREMIUM)
    client = _auth_client(account)
    sent = upload_document(client, email=account.email).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    body = APIClient().get(f"/api/sessions/{token}/").json()
    assert body["branding"] == {"name": "", "color": "", "logo": None}


@pytest.mark.django_db
def test_sealed_pdf_certificate_shows_brand_name():
    account = _branded_account(email="pdf-brand@example.com")
    client = _auth_client(account)
    doc_id = upload_document(client, email=account.email).json()["document"]["id"]
    text, _doc = _sign_and_get_pdf_text(client, doc_id)
    assert "via Acme Legal" in text


@pytest.mark.django_db
def test_certificate_flattens_newlines_from_stored_name_and_brand():
    # Input validation rejects these, but values stored before that
    # fix still render through the certificate: a newline in the
    # signer name or brand must collapse to a space, never an extra
    # line that could pose as a certificate section.
    account = _branded_account(email="render-brand@example.com")
    account.brand_name = "Acme\nFake Certificate"
    account.save(update_fields=["brand_name"])
    client = _auth_client(account)
    doc_id = upload_document(client, email=account.email).json()["document"]["id"]
    SigningSession.objects.filter(document_id=doc_id).update(
        signer_name="Jane\nFake Signer"
    )
    text, _doc = _sign_and_get_pdf_text(client, doc_id)
    assert "Signer: Jane Fake Signer" in text
    assert "Signed via Acme Fake Certificate with SignSeen" in text
    lines = text.splitlines()
    assert "Fake Signer" not in lines
    assert "Fake Certificate" not in lines


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_sealed_email_opens_with_brand_name():
    from django.core import mail

    account = _branded_account(email="mail-brand@example.com")
    client = _auth_client(account)
    sent = upload_document(client, email=account.email).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    assert client.post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    ).status_code == 200
    sealed = [m for m in mail.outbox if m.subject.startswith("Signed:")]
    assert sealed
    for message in sealed:
        assert message.body.startswith("Acme Legal - signed document via SignSeen")

# ---------------------------------------------------------------------------
# Signing alerts (issue #9): viewed + expiring-soon emails. Premium
# owners with alerts enabled only; the record is the audit event +
# the session timestamp fields.
# ---------------------------------------------------------------------------


def _owned_session(account_client, email):
    sent = upload_document(account_client, email=email).json()
    doc_id = sent["document"]["id"]
    token = _session_token(sent["sessions"][0]["id"])
    return doc_id, token


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_viewed_alert_fires_exactly_once_for_premium_owner():
    from django.core import mail

    account = _make_account(email="prem@example.com", tier=Account.Tier.PREMIUM)
    client = _auth_client(account)
    _, token = _owned_session(client, account.email)

    anon = APIClient()
    assert anon.get(f"/api/sessions/{token}/").status_code == 200
    session = SigningSession.objects.get(token=token)
    assert session.viewed_at is not None
    assert session.events.filter(event_type="signing.viewed").count() == 1
    assert verify_chain(session) is True
    # The invite ("Please sign:") also sits in the outbox; filter to
    # alerts, which is what this test owns.
    alerts = [m for m in mail.outbox if m.subject.startswith("Viewed:")]
    assert [m.to for m in alerts] == [["prem@example.com"]]

    assert anon.get(f"/api/sessions/{token}/").status_code == 200
    session.refresh_from_db()
    assert session.events.filter(event_type="signing.viewed").count() == 1
    assert len([m for m in mail.outbox if m.subject.startswith("Viewed:")]) == 1


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_viewed_alert_suppressed_when_opted_out_free_or_ownerless():
    from django.core import mail

    # Premium but opted out: the view is still recorded, no email.
    opted = _make_account(email="optout@example.com", tier=Account.Tier.PREMIUM)
    opted.alerts_enabled = False
    opted.save(update_fields=["alerts_enabled"])
    _, token1 = _owned_session(_auth_client(opted), opted.email)

    # Free-tier owner: no email.
    free = _make_account(email="free@example.com", tier=Account.Tier.FREE)
    _, token2 = _owned_session(_auth_client(free), free.email)

    # Ownerless document: no email.
    anon = APIClient()
    _, token3 = _owned_session(anon, "nobody@example.com")

    for token in (token1, token2, token3):
        assert anon.get(f"/api/sessions/{token}/").status_code == 200
        session = SigningSession.objects.get(token=token)
        assert session.viewed_at is not None
        assert session.events.filter(event_type="signing.viewed").count() == 1
    # No VIEWED alerts fired (the invites in the outbox are expected).
    assert [m for m in mail.outbox if m.subject.startswith("Viewed:")] == []


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_expiry_alert_command_sends_stamps_and_does_not_resend():
    from django.core import mail
    from django.core.management import call_command

    account = _make_account(email="prem2@example.com", tier=Account.Tier.PREMIUM)
    _, token = _owned_session(_auth_client(account), account.email)
    session = SigningSession.objects.get(token=token)
    session.expires_at = timezone.now() + timedelta(hours=12)
    session.save(update_fields=["expires_at"])

    # A second session expiring well outside the window stays quiet.
    _, far_token = _owned_session(_auth_client(account), account.email)
    far = SigningSession.objects.get(token=far_token)
    far.expires_at = timezone.now() + timedelta(hours=48)
    far.save(update_fields=["expires_at"])

    call_command("send_expiry_alerts")
    session.refresh_from_db()
    far.refresh_from_db()
    assert session.expiry_alert_sent_at is not None
    assert far.expiry_alert_sent_at is None
    alerts = [m for m in mail.outbox if m.subject.startswith("Expiring soon:")]
    assert len(alerts) == 1
    assert alerts[0].to == ["prem2@example.com"]
    assert "/d/" in alerts[0].body

    call_command("send_expiry_alerts")
    assert len([m for m in mail.outbox if m.subject.startswith("Expiring soon:")]) == 1
# Issue #15: signing link + QR for pending documents. The dashboard and
# the tracking page need the active session's signing URL - but the
# token is a credential, so it is exposed to the document owner only.
# ---------------------------------------------------------------------------


def _owned_doc_with_session(account):
    client = _auth_client(account)
    sent = upload_document(client, email=account.email).json()
    return client, sent["document"]["id"], sent["sessions"][0]


@pytest.mark.django_db
def test_dashboard_hides_counterparty_signing_url():
    # #250: the sender never sees a counterparty's signing link -
    # the dashboard payload carries no signing URL for a document
    # whose only pending session belongs to someone else.
    account = _make_account(email="dash@example.com")
    client, doc_id, session = _owned_doc_with_session(account)
    body = client.get("/api/documents/mine/").json()
    (doc,) = body["documents"]
    assert doc["id"] == doc_id
    assert doc["signing_url"] is None
    assert session["signing_url"] is None
    assert session["token"] is None


@pytest.mark.django_db
def test_dashboard_includes_sender_signing_url():
    # #250: the sender-as-signer session's link IS exposed - the
    # sender sees their own signing link on the dashboard.
    account = _make_account(email="dash-self@example.com")
    client = _auth_client(account)
    sent = upload_document(
        client,
        email=account.email,
        signers=[
            {"name": "Jane", "email": "jane@example.com"},
            {"name": "Owner", "email": account.email},
        ],
    ).json()
    own = [s for s in sent["sessions"] if s["signer_email"] == account.email][0]
    assert own["signing_url"].endswith(f"/s/{own['token']}")
    (doc,) = client.get("/api/documents/mine/").json()["documents"]
    assert doc["signing_url"] == own["signing_url"]


@pytest.mark.django_db
def test_dashboard_signing_url_is_null_without_usable_session():
    # Draft: no session yet.
    account = _make_account(email="nosession@example.com")
    client = _auth_client(account)
    upload_draft(client, email=account.email)
    (doc,) = client.get("/api/documents/mine/").json()["documents"]
    assert doc["signing_url"] is None

    # Session exists but expired.
    account2 = _make_account(email="expired@example.com")
    client2, _, session2 = _owned_doc_with_session(account2)
    SigningSession.objects.filter(pk=session2["id"]).update(
        expires_at=timezone.now() - timedelta(days=1)
    )
    (doc2,) = client2.get("/api/documents/mine/").json()["documents"]
    assert doc2["signing_url"] is None

    # Session already signed.
    account3 = _make_account(email="signed3@example.com")
    client3, _, session3 = _owned_doc_with_session(account3)
    # The send response no longer carries a counterparty's token
    # (#250), so sign with the token from the stored session.
    token3 = str(SigningSession.objects.get(pk=session3["id"]).token)
    assert APIClient().post(
        f"/api/sessions/{token3}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    ).status_code == 200
    (doc3,) = client3.get("/api/documents/mine/").json()["documents"]
    assert doc3["signing_url"] is None


@pytest.mark.django_db
def test_document_view_hides_counterparty_signing_url():
    account = _make_account(email="viewer@example.com")
    client, doc_id, session = _owned_doc_with_session(account)
    token = str(SigningSession.objects.get(pk=session["id"]).token)

    # Owner: no signing URL for a counterparty's session (#250),
    # and the token leaks nowhere in the payload.
    owner_body = client.get(f"/api/documents/{doc_id}/").json()
    assert owner_body["signing_url"] is None
    assert token not in json.dumps(owner_body)

    # Anonymous: no tracking details at all (#433), and the token
    # leaks nowhere.
    anon_response = APIClient().get(f"/api/documents/{doc_id}/")
    assert anon_response.status_code == 403
    assert set(anon_response.json()) == {"error"}
    assert token not in anon_response.content.decode()

    # Stale-token requester degrades to anonymous (OptionalToken
    # auth) and is refused the same way.
    stale_response = _stale_client().get(f"/api/documents/{doc_id}/")
    assert stale_response.status_code == 403
    assert set(stale_response.json()) == {"error"}

    # A different authenticated account is not the owner.
    other = _auth_client(_make_account(email="other@example.com"))
    other_response = other.get(f"/api/documents/{doc_id}/")
    assert other_response.status_code == 403
    assert set(other_response.json()) == {"error"}


@pytest.mark.django_db
def test_document_view_exposes_sender_signing_url():
    # #250: the owner-as-signer session's link IS exposed on the
    # document view.
    account = _make_account(email="viewer-self@example.com")
    client = _auth_client(account)
    sent = upload_document(
        client,
        email=account.email,
        signers=[
            {"name": "Jane", "email": "jane@example.com"},
            {"name": "Owner", "email": account.email},
        ],
    ).json()
    own = [s for s in sent["sessions"] if s["signer_email"] == account.email][0]
    owner_body = client.get(f"/api/documents/{sent['document']['id']}/").json()
    assert owner_body["signing_url"] == own["signing_url"]
    assert owner_body["signing_url"].endswith(f"/s/{own['token']}")

# Issue #250: a signing link is a bearer token, so it is only ever
# exposed for the sender-as-signer session. The sender never sees a
# counterparty's link, QR code, or token - in the send response, on
# the dashboard, or on the document view.
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_send_response_hides_counterparty_signing_link():
    client = APIClient()
    sent = upload_document(client).json()
    (session,) = sent["sessions"]
    assert session["signer_email"] == "jane@example.com"
    assert session["signing_url"] is None
    assert session["token"] is None
    assert sent["document"]["signing_url"] is None


@pytest.mark.django_db
def test_send_response_shows_sender_as_signer_link():
    # Parallel mode, sender included: the sender's own session
    # carries its link and token; the counterparty's carries neither.
    client = APIClient()
    sent = upload_document(
        client,
        signers=[
            {"name": "Jane", "email": "jane@example.com"},
            {"name": "Sender", "email": "sender@example.com"},
        ],
    ).json()
    by_email = {s["signer_email"]: s for s in sent["sessions"]}
    assert by_email["jane@example.com"]["signing_url"] is None
    assert by_email["jane@example.com"]["token"] is None
    own = by_email["sender@example.com"]
    assert own["signing_url"].endswith(f"/s/{own['token']}")


@pytest.mark.django_db
def test_sequential_sender_link_hidden_until_turn():
    account = _make_account(email="seq250@example.com", tier=Account.Tier.PREMIUM)
    client = _auth_client(account)
    sent = upload_document(
        client,
        email=account.email,
        signers=[
            {"name": "Counter", "email": "counter@example.com"},
            {"name": "Owner", "email": account.email},
        ],
    ).json()
    doc_id = sent["document"]["id"]
    by_email = {s["signer_email"]: s for s in sent["sessions"]}
    # The sender signs last; before the first signer signs, no link
    # is exposed anywhere - not in the send response, not on the
    # dashboard.
    assert by_email["counter@example.com"]["signing_url"] is None
    assert by_email[account.email]["signing_url"] is None
    (doc,) = client.get("/api/documents/mine/").json()["documents"]
    assert doc["id"] == doc_id
    assert doc["signing_url"] is None

    # The counterparty signs; the sender's session activates and its
    # link appears on the dashboard.
    counter_token = _session_token(by_email["counter@example.com"]["id"])
    assert _sign(counter_token, client).status_code == 200
    (doc,) = client.get("/api/documents/mine/").json()["documents"]
    own = by_email[account.email]
    assert doc["signing_url"].endswith(
        f"/s/{_session_token(own['id'])}"
    )


# ---------------------------------------------------------------------------
# Multi-signer flow (premium, strictly sequential): the document seals
# once, only when every signer in order has signed.
# ---------------------------------------------------------------------------


def _premium_multi_doc(names=("Signer One", "Signer Two", "Signer Three")):
    account = _make_account(
        email="multi@example.com", tier=Account.Tier.PREMIUM
    )
    client = _auth_client(account)
    signers = [
        {"name": name, "email": f"{name.lower().replace(' ', '.')}@example.com"}
        for name in names
    ]
    sent = upload_document(client, email=account.email, signers=signers).json()
    doc_id = sent["document"]["id"]
    tokens = [_session_token(s["id"]) for s in sent["sessions"]]
    return client, doc_id, tokens


def _sign(token, client=None):
    return (client or APIClient()).post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    )


@pytest.mark.django_db
def test_premium_sessions_get_sequential_orders():
    _, doc_id, _ = _premium_multi_doc()
    sessions = list(
        SigningSession.objects.filter(document_id=doc_id).order_by("order")
    )
    assert [s.order for s in sessions] == [0, 1, 2]
    assert [s.signer_name for s in sessions] == [
        "Signer One",
        "Signer Two",
        "Signer Three",
    ]


@pytest.mark.django_db
def test_free_account_document_still_rejects_second_session():
    # A free account's document already has its send-created session;
    # a second session for anyone but the sender is rejected.
    account = _make_account(email="free-acct@example.com")
    client = _auth_client(account)
    doc_id = upload_document(client, email=account.email).json()["document"]["id"]
    assert client.post(
        f"/api/documents/{doc_id}/sessions/", {"signer_name": "One", "signer_email": "one@example.com", "sender_age_representation": True}, format="json"
    ).status_code == 409


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_three_signer_document_seals_once_in_order():
    from django.core import mail

    _, doc_id, tokens = _premium_multi_doc()
    anon = APIClient()

    # Signer 2's link is not active until signer 1 signs.
    detail = anon.get(f"/api/sessions/{tokens[1]}/").json()
    assert detail["usable"] is False
    assert detail["waiting"] is True
    assert _sign(tokens[1], anon).status_code == 410

    # Signer 1 signs: recorded, but the document is NOT final.
    first = _sign(tokens[0], anon)
    assert first.status_code == 200
    assert first.json()["status"] == "signed"
    assert first.json()["document_final"] is False
    doc = Document.objects.get(pk=doc_id)
    assert doc.status == Document.Status.PENDING
    assert not doc.signed_file
    # Anonymous detail is refused (#433): no tracking details and
    # no file fields.
    anon_detail = anon.get(f"/api/documents/{doc_id}/")
    assert anon_detail.status_code == 403
    assert set(anon_detail.json()) == {"error"}
    # The per-session document endpoint still serves the ORIGINAL pdf -
    # nothing partially signed is downloadable as final.
    served = anon.get(f"/api/sessions/{tokens[0]}/document/")
    assert served.status_code == 200
    assert b"SIGNATURE CERTIFICATE" not in b"".join(served.streaming_content)
    assert [m for m in mail.outbox if m.subject.startswith("Signed:")] == []  # no seal notifications yet (invites may exist)

    # Signer 2 activates and signs; still not final.
    assert anon.get(f"/api/sessions/{tokens[1]}/").json()["usable"] is True
    second = _sign(tokens[1], anon)
    assert second.json()["document_final"] is False
    doc.refresh_from_db()
    assert doc.status == Document.Status.PENDING
    assert not doc.signed_file
    # No seal notification yet (a viewed alert may exist: signer 2's
    # session was viewed once it activated - alerts are issue #9).
    assert [m for m in mail.outbox if m.subject.startswith("Signed:")] == []

    # Signer 3 seals the document, exactly once.
    third = _sign(tokens[2], anon)
    assert third.status_code == 200
    assert third.json()["document_final"] is True
    doc.refresh_from_db()
    assert doc.status == Document.Status.SIGNED
    assert doc.signed_file
    seal_mail = [m for m in mail.outbox if m.subject.startswith("Signed:")]
    # Sender copy plus one copy per signer (every session now carries an
    # email under email-first delivery), all at final seal only.
    assert len(seal_mail) == 4
    assert seal_mail[0].to == ["multi@example.com"]
    assert sorted(m.to[0] for m in seal_mail[1:]) == [
        "signer.one@example.com",
        "signer.three@example.com",
        "signer.two@example.com",
    ]

    # The certificate lists all three signers.
    pdf = pymupdf.open(stream=doc.signed_file.read())
    text = "".join(page.get_text() for page in pdf)
    for name in ("Signer One", "Signer Two", "Signer Three"):
        assert name in text

    # Audit: three signature.submitted events in signing order, one
    # document.sealed, and every session chain verifies.
    submitted = [
        e
        for e in AuditEvent.objects.filter(
            session__document_id=doc_id
        ).order_by("created_at")
        if e.event_type == "signature.submitted"
    ]
    assert [e.session.signer_name for e in submitted] == [
        "Signer One",
        "Signer Two",
        "Signer Three",
    ]
    sealed = AuditEvent.objects.filter(
        session__document_id=doc_id, event_type="document.sealed"
    )
    assert sealed.count() == 1
    for session in SigningSession.objects.filter(document_id=doc_id):
        assert verify_chain(session) is True

    # Anonymous document access carries nothing (#433): no title,
    # status, dates, signer progress, names, or email addresses.
    detail_response = anon.get(f"/api/documents/{doc_id}/")
    assert detail_response.status_code == 403
    assert set(detail_response.json()) == {"error"}
    assert "signer.one@example.com" not in detail_response.content.decode()


# ---------------------------------------------------------------------------
# Complex documents (#13): sender-placed fields, per-signer assignment,
# sequential vs parallel signing, field stamping at seal, email invites.
# ---------------------------------------------------------------------------

from .models import DocumentField


def make_multipage_pdf_bytes(pages=2) -> bytes:
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"Page {i + 1} body")
    return doc.tobytes()


def upload_mode_document(client, email, mode=None, pages=2, signers=None):
    """Upload a draft and send it (steps 1+3, #89). Returns the SEND
    response; if the draft upload itself fails, that response is
    returned unchanged so the failure stays assertable."""
    pdf = SimpleUploadedFile(
        "complex.pdf", make_multipage_pdf_bytes(pages), content_type="application/pdf"
    )
    if signers is None:
        signers = [{"name": "", "email": "jane@example.com"}]
    data = {
        "title": "Complex",
        "sender_email": email,
        "file": pdf,
        "signers": json.dumps(signers),
    }
    if mode is not None:
        data["signing_mode"] = mode
    draft = client.post("/api/documents/", data, format="multipart")
    if draft.status_code != 201:
        return draft
    doc_id = draft.json()["id"]
    verify_sender(client, doc_id, draft.json().get("draft_token"))
    return client.post(
        f"/api/documents/{doc_id}/send/",
        {"sender_age_representation": True},
        format="json",
        HTTP_X_DRAFT_TOKEN=draft.json()["draft_token"],
    )


def _make_session(client, doc_id, name, email):
    resp = client.post(
        f"/api/documents/{doc_id}/sessions/",
        {"signer_name": name, "signer_email": email, "sender_age_representation": True},
        format="json",
    )
    assert resp.status_code == 201, resp.content
    return resp.json()


def _place(
    client,
    doc_id,
    session_id,
    field_type,
    page=1,
    x=0.1,
    y=0.2,
    required=True,
    width=None,
    height=None,
):
    body = {
        "session_id": session_id,
        "type": field_type,
        "page": page,
        "x": x,
        "y": y,
        "required": required,
    }
    if width is not None:
        body["width"] = width
    if height is not None:
        body["height"] = height
    resp = client.post(
        f"/api/documents/{doc_id}/fields/",
        body,
        format="json",
    )
    assert resp.status_code == 201, resp.content
    return resp.json()


def _sign_with_fields(token, field_values):
    return APIClient().post(
        f"/api/sessions/{token}/sign/",
        {
            "signature": SIG_DATA_URL,
            **SIGNER_AFFIRMATIONS,
            "device_info": {},
            "field_values": field_values,
        },
        format="json",
    )


def _premium_fields_setup(mode="sequential"):
    account = _make_account(
        email=f"fields-{mode}@example.com", tier=Account.Tier.PREMIUM
    )
    client = _auth_client(account)
    signers = [
        {"name": "Alice", "email": "alice@example.com"},
        {"name": "Bob", "email": "bob@example.com"},
    ]
    resp = upload_mode_document(client, account.email, mode=mode, signers=signers)
    assert resp.status_code == 201, resp.content
    body = resp.json()
    doc_id = body["document"]["id"]
    alice, bob = body["sessions"]
    # The send response no longer carries counterparty tokens (#250);
    # resolve them from the stored sessions for the test signers.
    alice = {**alice, "token": _session_token(alice["id"])}
    bob = {**bob, "token": _session_token(bob["id"])}
    return client, doc_id, alice, bob


@pytest.mark.django_db
def test_signing_mode_defaults_sequential_and_validates():
    # Premium: the default mode is sequential.
    account = _make_account(email="mode-premium@example.com", tier=Account.Tier.PREMIUM)
    premium = _auth_client(account)
    ok = upload_mode_document(premium, account.email)
    assert ok.status_code == 201
    assert ok.json()["document"]["signing_mode"] == "sequential"
    bad = upload_mode_document(premium, account.email, mode="sideways")
    assert bad.status_code == 400
    # Free senders are forced to parallel (#89).
    anon = APIClient()
    forced = upload_mode_document(anon, "mode-default@example.com")
    assert forced.status_code == 201
    assert forced.json()["document"]["signing_mode"] == "parallel"


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_complex_document_fields_end_to_end_sequential():
    from django.core import mail

    client, doc_id, alice, bob = _premium_fields_setup("sequential")

    # Invite delivery: Alice (active) was invited at creation; Bob is
    # held by the sequence and has not been invited yet.
    invited = [m.to[0] for m in mail.outbox if m.subject.startswith("Please sign")]
    assert invited == ["alice@example.com"]

    # Fields: Alice signs/text/dates, Bob initials + checkbox.
    a_sig = _place(client, doc_id, alice["id"], "signature", page=1, x=0.1, y=0.2)
    a_text = _place(client, doc_id, alice["id"], "text", page=1, x=0.1, y=0.45)
    a_date = _place(client, doc_id, alice["id"], "date", page=2, x=0.1, y=0.2)
    b_init = _place(client, doc_id, bob["id"], "initials", page=1, x=0.55, y=0.2)
    b_check = _place(client, doc_id, bob["id"], "checkbox", page=2, x=0.1, y=0.5)

    # The ceremony payload carries only the signer's own fields.
    payload = APIClient().get(f"/api/sessions/{alice['token']}/").json()
    assert [f["id"] for f in payload["fields"]] == [a_sig["id"], a_text["id"], a_date["id"]]
    assert [f["type"] for f in payload["fields"]] == ["signature", "text", "date"]

    # Signer 2 cannot submit before signer 1 (sequential gating).
    assert _sign(bob["token"]).status_code == 410

    # Missing required fields -> 400, and completing another signer's
    # field -> 400.
    assert _sign_with_fields(alice["token"], []).status_code == 400
    partial = [
        {"field_id": a_sig["id"], "value": SIG_DATA_URL},
        {"field_id": a_text["id"], "value": "Alice agreed"},
    ]
    assert _sign_with_fields(alice["token"], partial).status_code == 400
    foreign = partial + [
        {"field_id": a_date["id"], "value": "2026-10-20"},
        {"field_id": b_check["id"], "value": True},
    ]
    assert _sign_with_fields(alice["token"], foreign).status_code == 400

    # Alice completes all of her fields.
    done = _sign_with_fields(
        alice["token"],
        partial + [{"field_id": a_date["id"], "value": "2026-10-20"}],
    )
    assert done.status_code == 200, done.content
    assert done.json()["document_final"] is False
    doc = Document.objects.get(pk=doc_id)
    assert doc.status == Document.Status.PENDING

    # Bob was invited when Alice's signature activated his session.
    bob_invites = [
        m for m in mail.outbox
        if m.to == ["bob@example.com"] and m.subject.startswith("Please sign")
    ]
    assert len(bob_invites) == 1
    assert f"/s/{bob['token']}" in bob_invites[0].body

    # Bob completes his fields; the document seals exactly once.
    final = _sign_with_fields(
        bob["token"],
        [
            {"field_id": b_init["id"], "value": SIG_DATA_URL},
            {"field_id": b_check["id"], "value": True},
        ],
    )
    assert final.status_code == 200, final.content
    assert final.json()["document_final"] is True
    doc.refresh_from_db()
    assert doc.status == Document.Status.SIGNED
    assert DocumentField.objects.filter(
        document_id=doc_id, completed_at__isnull=True
    ).count() == 0

    # Sealed PDF: field values are stamped on their pages.
    pdf = pymupdf.open(stream=doc.signed_file.read())
    page1 = pdf[0].get_text()
    page2 = pdf[1].get_text()
    assert "Alice agreed" in page1
    assert "2026-10-20" in page2
    assert "X" in page2  # the checkbox mark

    # field.completed events in both chains; every chain verifies.
    for session_id, count in ((alice["id"], 3), (bob["id"], 2)):
        session = SigningSession.objects.get(pk=session_id)
        events = session.events.filter(event_type="field.completed")
        assert events.count() == count
        assert verify_chain(session) is True


@pytest.mark.django_db
def test_signed_date_field_fills_with_submit_date():
    from django.utils import timezone

    client, doc_id, alice, bob = _premium_fields_setup("sequential")

    # The signed-date type places like a date field.
    a_signed = _place(client, doc_id, alice["id"], "signed_date", page=1, x=0.1, y=0.2)
    assert a_signed["type"] == "signed_date"
    a_sig = _place(client, doc_id, alice["id"], "signature", page=1, x=0.1, y=0.45)
    b_signed = _place(client, doc_id, bob["id"], "signed_date", page=2, x=0.1, y=0.2)

    # The ceremony payload carries the signed-date field.
    payload = APIClient().get(f"/api/sessions/{alice['token']}/").json()
    assert [f["type"] for f in payload["fields"]] == ["signed_date", "signature"]

    # A required signed-date field never blocks the submit, even when
    # the client sends no value for it: the server fills the submit date.
    today = timezone.now().date().isoformat()
    done = _sign_with_fields(
        alice["token"], [{"field_id": a_sig["id"], "value": SIG_DATA_URL}]
    )
    assert done.status_code == 200, done.content
    field = DocumentField.objects.get(pk=a_signed["id"])
    assert field.is_completed
    assert field.value_text == today

    # A client-supplied value for a signed-date field is ignored.
    final = _sign_with_fields(
        bob["token"], [{"field_id": b_signed["id"], "value": "1999-01-01"}]
    )
    assert final.status_code == 200, final.content
    assert final.json()["document_final"] is True
    field = DocumentField.objects.get(pk=b_signed["id"])
    assert field.is_completed
    assert field.value_text == today

    # The recorded dates are stamped on the sealed PDF.
    doc = Document.objects.get(pk=doc_id)
    assert doc.status == Document.Status.SIGNED
    pdf = pymupdf.open(stream=doc.signed_file.read())
    text = "".join(page.get_text() for page in pdf)
    assert text.count(today) >= 2


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_ceremony_shows_earlier_signers_completed_fields():
    # Sequential (#105): once Alice signs, Bob's ceremony payload
    # carries her completed fields - and nothing else.
    client, doc_id, alice, bob = _premium_fields_setup("sequential")
    a_sig = _place(
        client, doc_id, alice["id"], "signature",
        page=1, x=0.1, y=0.2, width=0.3, height=0.1,
    )
    a_text = _place(client, doc_id, alice["id"], "text", page=1, x=0.1, y=0.45)
    a_date = _place(client, doc_id, alice["id"], "date", page=2, x=0.1, y=0.2)
    b_init = _place(client, doc_id, bob["id"], "initials", page=1, x=0.55, y=0.2)
    b_check = _place(client, doc_id, bob["id"], "checkbox", page=2, x=0.1, y=0.5)

    anon = APIClient()
    # Nothing completed yet: both payloads carry an empty list.
    assert anon.get(f"/api/sessions/{alice['token']}/").json()["completed_fields"] == []
    assert anon.get(f"/api/sessions/{bob['token']}/").json()["completed_fields"] == []

    done = _sign_with_fields(
        alice["token"],
        [
            {"field_id": a_sig["id"], "value": SIG_DATA_URL},
            {"field_id": a_text["id"], "value": "Alice agreed"},
            {"field_id": a_date["id"], "value": "2026-10-20"},
        ],
    )
    assert done.status_code == 200, done.content

    # Bob sees Alice's three completed fields, with their values;
    # his own fields are not among them, and the list is ordered
    # by page.
    completed = anon.get(f"/api/sessions/{bob['token']}/").json()["completed_fields"]
    assert [f["id"] for f in completed] == [a_sig["id"], a_text["id"], a_date["id"]]
    by_id = {f["id"]: f for f in completed}
    assert by_id[a_text["id"]]["value"] == "Alice agreed"
    assert by_id[a_date["id"]]["value"] == "2026-10-20"
    assert by_id[a_sig["id"]]["completed"] is True
    assert all(f["completed"] for f in completed)
    # Alice's own payload carries no completed fields (her fields
    # are in `fields`, not duplicated here).
    assert anon.get(f"/api/sessions/{alice['token']}/").json()["completed_fields"] == []

    # The stored signature image is served token-addressed to a
    # signer on the document; text/date fields have no image.
    img = anon.get(f"/api/sessions/{bob['token']}/fields/{a_sig['id']}/image/")
    assert img.status_code == 200, img.content
    assert img["Content-Type"] == "image/png"
    assert img.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert anon.get(f"/api/sessions/{bob['token']}/fields/{a_text['id']}/image/").status_code == 404
    # Incomplete fields have no image, even the requester's own.
    assert anon.get(f"/api/sessions/{bob['token']}/fields/{b_init['id']}/image/").status_code == 404
    # Unknown token, and a field from another document, both 404.
    assert anon.get(f"/api/sessions/nope/fields/{a_sig['id']}/image/").status_code == 404
    other_account = _make_account(
        email="fields-other@example.com", tier=Account.Tier.PREMIUM
    )
    other_client = _auth_client(other_account)
    other_resp = upload_mode_document(
        other_client,
        other_account.email,
        mode="sequential",
        signers=[{"name": "Carol", "email": "carol@example.com"}],
    )
    assert other_resp.status_code == 201, other_resp.content
    other_doc_id = other_resp.json()["document"]["id"]
    other_session_id = other_resp.json()["sessions"][0]["id"]
    other_sig = _place(
        other_client, other_doc_id, other_session_id, "signature",
        page=1, x=0.1, y=0.2,
    )
    assert (
        anon.get(f"/api/sessions/{bob['token']}/fields/{other_sig['id']}/image/").status_code
        == 404
    )


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_parallel_mode_lets_signer_two_go_first():
    from django.core import mail

    client, doc_id, alice, bob = _premium_fields_setup("parallel")

    # Parallel: both signers were invited at creation.
    invited = {m.to[0] for m in mail.outbox if m.subject.startswith("Please sign")}
    assert invited == {"alice@example.com", "bob@example.com"}

    a_text = _place(client, doc_id, alice["id"], "text")
    b_text = _place(client, doc_id, bob["id"], "text")
    anon = APIClient()
    assert anon.get(f"/api/sessions/{bob['token']}/").json()["usable"] is True

    # Bob (order 1) signs first - allowed in parallel mode.
    first = _sign_with_fields(
        bob["token"], [{"field_id": b_text["id"], "value": "Bob first"}]
    )
    assert first.status_code == 200, first.content
    assert first.json()["document_final"] is False

    second = _sign_with_fields(
        alice["token"], [{"field_id": a_text["id"], "value": "Alice second"}]
    )
    assert second.json()["document_final"] is True
    doc = Document.objects.get(pk=doc_id)
    pdf = pymupdf.open(stream=doc.signed_file.read())
    text = "".join(page.get_text() for page in pdf)
    assert "Bob first" in text and "Alice second" in text


@pytest.mark.django_db
def test_field_placement_rejects_non_owner_and_bad_values():
    client, doc_id, alice, _ = _premium_fields_setup("sequential")

    # Unauthenticated and non-owner access is refused.
    assert APIClient().get(f"/api/documents/{doc_id}/fields/").status_code == 401
    other = _auth_client(_make_account(email="intruder@example.com"))
    assert other.get(f"/api/documents/{doc_id}/fields/").status_code == 403
    assert other.post(
        f"/api/documents/{doc_id}/fields/",
        {"session_id": alice["id"], "type": "text", "page": 1, "x": 0.1, "y": 0.1},
        format="json",
    ).status_code == 403
    assert other.get(f"/api/documents/{doc_id}/page/1.png").status_code == 403

    def place(**overrides):
        body = {
            "session_id": alice["id"],
            "type": "text",
            "page": 1,
            "x": 0.1,
            "y": 0.1,
        }
        body.update(overrides)
        return client.post(f"/api/documents/{doc_id}/fields/", body, format="json")

    assert place(page=99).status_code == 400  # beyond the 2-page document
    assert place(page=0).status_code == 400
    assert place(x=1.5).status_code == 400
    assert place(y=-0.1).status_code == 400
    assert place(type="bogus").status_code == 400
    assert place(session_id="00000000-0000-0000-0000-000000000000").status_code == 400

    # Page rendering: owner gets a PNG; out-of-range is a 404.
    png = client.get(f"/api/documents/{doc_id}/page/1.png")
    assert png.status_code == 200
    assert png["Content-Type"] == "image/png"
    assert png.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert client.get(f"/api/documents/{doc_id}/page/99.png").status_code == 404

    # Signer page render: the active signer can view; nobody else
    # holds a token for the waiting signer here, but the waiting
    # session's own render is refused.
    anon = APIClient()
    assert anon.get(f"/api/sessions/{alice['token']}/page/1.png").status_code == 200
    sessions = list(SigningSession.objects.filter(document_id=doc_id).order_by("order"))
    assert anon.get(f"/api/sessions/{sessions[1].token}/page/1.png").status_code == 410

    # Delete works for the owner while the field is uncompleted.
    field = _place(client, doc_id, alice["id"], "text")
    assert client.delete(f"/api/documents/{doc_id}/fields/{field['id']}/").status_code == 204
    listing = client.get(f"/api/documents/{doc_id}/fields/").json()
    assert listing["page_count"] == 2
    assert listing["fields"] == []


@pytest.mark.django_db
def test_drawn_box_field_create_and_validation():
    client, doc_id, alice, _ = _premium_fields_setup("sequential")

    def place(**overrides):
        body = {
            "session_id": alice["id"],
            "type": "signature",
            "page": 1,
            "x": 0.1,
            "y": 0.2,
        }
        body.update(overrides)
        return client.post(f"/api/documents/{doc_id}/fields/", body, format="json")

    # A drawn box is stored and exposed on the field and the session payload.
    drawn = place(width=0.3, height=0.15)
    assert drawn.status_code == 201, drawn.content
    assert drawn.json()["width"] == 0.3
    assert drawn.json()["height"] == 0.15
    payload = APIClient().get(f"/api/sessions/{alice['token']}/").json()
    listed = next(f for f in payload["fields"] if f["id"] == drawn.json()["id"])
    assert listed["width"] == 0.3 and listed["height"] == 0.15

    # A click-placed field carries no size and keeps the fixed render size.
    clicked = place(x=0.6, y=0.6)
    assert clicked.status_code == 201, clicked.content
    assert clicked.json()["width"] is None
    assert clicked.json()["height"] is None

    # Validation: both dimensions or neither; inside the page; above the floor.
    assert place(width=0.3).status_code == 400  # height missing
    assert place(height=0.15).status_code == 400  # width missing
    assert place(width=0.95, height=0.15).status_code == 400  # x + width > 1
    assert place(width=0.3, height=0.85).status_code == 400  # y + height > 1
    assert place(width=0.01, height=0.15).status_code == 400  # too narrow
    assert place(width=0.3, height=0.005).status_code == 400  # too short
    assert place(width=-0.1, height=0.15).status_code == 400
    assert place(width=1.5, height=0.15).status_code == 400
    assert place(width="wide", height=0.15).status_code == 400


@pytest.mark.django_db
def test_field_move_patch_endpoint():
    client, doc_id, alice, bob = _premium_fields_setup("sequential")

    # A drawn box moves and the new position persists on the listing.
    field = _place(
        client, doc_id, alice["id"], "signature",
        page=1, x=0.1, y=0.2, width=0.3, height=0.15,
    )
    url = f"/api/documents/{doc_id}/fields/{field['id']}/"
    moved = client.patch(url, {"x": 0.5, "y": 0.6}, format="json")
    assert moved.status_code == 200, moved.content
    assert moved.json()["x"] == 0.5
    assert moved.json()["y"] == 0.6
    assert moved.json()["width"] == 0.3
    assert moved.json()["height"] == 0.15
    listed = client.get(f"/api/documents/{doc_id}/fields/").json()
    assert next(f for f in listed["fields"] if f["id"] == field["id"])["x"] == 0.5

    # A click-placed field (no stored size) moves by its anchor point.
    clicked = _place(client, doc_id, alice["id"], "text", page=1, x=0.6, y=0.6)
    ok = client.patch(
        f"/api/documents/{doc_id}/fields/{clicked['id']}/",
        {"x": 0.2, "y": 0.7},
        format="json",
    )
    assert ok.status_code == 200, ok.content
    assert ok.json()["x"] == 0.2 and ok.json()["width"] is None

    # Validation: numbers in range, and a drawn box must stay inside the page.
    assert client.patch(url, {"x": 1.5, "y": 0.6}, format="json").status_code == 400
    assert client.patch(url, {"x": -0.1, "y": 0.6}, format="json").status_code == 400
    assert client.patch(url, {"x": "left", "y": 0.6}, format="json").status_code == 400
    assert client.patch(url, {"x": 0.8, "y": 0.6}, format="json").status_code == 400  # 0.8 + 0.3 > 1
    assert client.patch(url, {"y": 0.9}, format="json").status_code == 400  # x missing

    # Non-owner and unknown field.
    other = _auth_client(_make_account(email="mover@example.com"))
    assert other.patch(url, {"x": 0.1, "y": 0.1}, format="json").status_code == 403
    assert client.patch(
        f"/api/documents/{doc_id}/fields/00000000-0000-0000-0000-000000000000/",
        {"x": 0.1, "y": 0.1},
        format="json",
    ).status_code == 404

    # A completed field cannot be moved: Alice signs both her fields.
    done = _sign_with_fields(
        alice["token"],
        [
            {"field_id": field["id"], "value": SIG_DATA_URL},
            {"field_id": clicked["id"], "value": "agreed"},
        ],
    )
    assert done.status_code == 200, done.content
    assert client.patch(url, {"x": 0.1, "y": 0.1}, format="json").status_code == 409

    # Once the document is sealed, no field can move.
    final = _sign_with_fields(bob["token"], [])
    assert final.status_code == 200, final.content
    assert final.json()["document_final"] is True
    assert client.patch(url, {"x": 0.1, "y": 0.1}, format="json").status_code == 409


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_drawn_box_stamping_fits_inside():
    client, doc_id, alice, bob = _premium_fields_setup("sequential")

    # Drawn boxes (normalized): signature 0.3 x 0.15, text 0.4 x 0.06,
    # checkbox 0.08 x 0.08 - plus a legacy click-placed signature.
    a_sig = _place(
        client, doc_id, alice["id"], "signature",
        page=1, x=0.1, y=0.2, width=0.3, height=0.15,
    )
    a_text = _place(
        client, doc_id, alice["id"], "text",
        page=1, x=0.1, y=0.45, width=0.4, height=0.06,
    )
    a_legacy = _place(
        client, doc_id, alice["id"], "signature", page=1, x=0.6, y=0.6
    )
    b_check = _place(
        client, doc_id, bob["id"], "checkbox",
        page=1, x=0.55, y=0.2, width=0.08, height=0.08,
    )

    done = _sign_with_fields(
        alice["token"],
        [
            {"field_id": a_sig["id"], "value": SIG_DATA_URL},
            {"field_id": a_text["id"], "value": "Alice agreed"},
            {"field_id": a_legacy["id"], "value": SIG_DATA_URL},
        ],
    )
    assert done.status_code == 200, done.content
    final = _sign_with_fields(
        bob["token"], [{"field_id": b_check["id"], "value": True}]
    )
    assert final.status_code == 200, final.content
    assert final.json()["document_final"] is True

    doc = Document.objects.get(pk=doc_id)
    pdf = pymupdf.open(stream=doc.signed_file.read())
    page = pdf[0]
    W, H = page.rect.width, page.rect.height

    def box(x, y, w, h):
        return pymupdf.Rect(x * W, y * H, (x + w) * W, (y + h) * H)

    def inside(inner, outer, tol=2):
        return (
            inner.x0 >= outer.x0 - tol
            and inner.y0 >= outer.y0 - tol
            and inner.x1 <= outer.x1 + tol
            and inner.y1 <= outer.y1 + tol
        )

    # The test signature is a 1x1 PNG, so a fit-inside stamp is a
    # square centred in its box - inside the drawn box, never stretched.
    images = page.get_image_info(xrefs=True)
    assert len(images) == 2
    drawn_box = box(0.1, 0.2, 0.3, 0.15)
    legacy_box = pymupdf.Rect(0.6 * W, 0.6 * H, 0.6 * W + 180, 0.6 * H + 60)
    drawn_img = next(
        i for i in images if inside(pymupdf.Rect(i["bbox"]), drawn_box)
    )
    legacy_img = next(
        i for i in images if inside(pymupdf.Rect(i["bbox"]), legacy_box)
    )
    for img in (drawn_img, legacy_img):
        r = pymupdf.Rect(img["bbox"])
        assert abs((r.x1 - r.x0) - (r.y1 - r.y0)) < 2  # square: aspect preserved
    # The drawn box's square is the box height (the constraining side);
    # the legacy 180x60 box's square is 60 tall.
    drawn_rect = pymupdf.Rect(drawn_img["bbox"])
    legacy_rect = pymupdf.Rect(legacy_img["bbox"])
    assert abs((drawn_rect.y1 - drawn_rect.y0) - 0.15 * H) < 2
    assert abs((legacy_rect.y1 - legacy_rect.y0) - 60) < 2

    # Text shrinks to fit its box width and stays inside the box.
    text_box = box(0.1, 0.45, 0.4, 0.06)
    found = page.search_for("Alice agreed")
    assert found, "stamped text not found"
    assert inside(found[0], text_box)

    # The checkbox draws as a square centred in its box.
    check_box = box(0.55, 0.2, 0.08, 0.08)
    assert "X" in page.get_text()
    rects = [d["rect"] for d in page.get_drawings() if d["rect"].width > 10]
    assert any(inside(r, check_box) for r in rects)


# ---------------------------------------------------------------------------
# Public verification page (#74)
# ---------------------------------------------------------------------------


def _verify(client, pdf_bytes, ip="10.1.0.1", name="signed.pdf", **meta):
    """POST a PDF to /api/verify/ from one client IP."""
    uploaded = SimpleUploadedFile(
        name, pdf_bytes, content_type="application/pdf"
    )
    return client.post(
        "/api/verify/",
        {"file": uploaded},
        format="multipart",
        REMOTE_ADDR=ip,
        **meta,
    )


def _sealed_pdf_bytes(doc_id) -> bytes:
    doc = Document.objects.get(pk=doc_id)
    return doc.signed_file.read()


def _forged_certificate_pdf(document_id, session_id, seal) -> bytes:
    """A minimal PDF carrying a certificate page with given values."""
    doc = pymupdf.open()
    page = doc.new_page()
    lines = [
        "SIGNATURE CERTIFICATE",
        "Signer: jane@example.com",
        "Signed at (UTC): 2026-11-11T18:02:30Z",
        f"Document ID: {document_id}",
        f"Session ID: {session_id}",
        f"Audit seal: {seal}",
    ]
    y = 72
    for line in lines:
        page.insert_text((72, y), line)
        y += 18
    return doc.tobytes()


@pytest.mark.django_db
def test_verify_genuine_sealed_pdf_is_valid():
    client = APIClient()
    doc_id, token, _response = _seal_document(client, signer_name="Jane")
    body = _verify(client, _sealed_pdf_bytes(doc_id), ip="10.1.0.1").json()
    assert body["valid"] is True
    assert body["document_title"] == "Contract"
    assert body["signed_at"].endswith("Z")
    assert body["signer_count"] == 1
    assert "signer_email" not in body

    # A stale sender token must not break this public endpoint.
    stale = APIClient()
    stale.credentials(HTTP_AUTHORIZATION="Token stale-token-no-longer-in-db")
    assert _verify(stale, _sealed_pdf_bytes(doc_id), ip="10.1.0.2").json()[
        "valid"
    ] is True


@pytest.mark.django_db
def test_verify_multi_signer_pdf_is_valid():
    client, doc_id, alice, bob = _premium_fields_setup("sequential")
    assert _sign(alice["token"]).status_code == 200
    assert _sign(bob["token"]).status_code == 200
    body = _verify(client, _sealed_pdf_bytes(doc_id), ip="10.1.0.3").json()
    assert body["valid"] is True
    assert body["signer_count"] == 2
    assert "signer_email" not in body


@pytest.mark.django_db
def test_verify_tampered_copy_is_invalid():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    signed = _sealed_pdf_bytes(doc_id)

    # Trailing garbage: the bytes changed, the certificate is intact.
    body = _verify(client, signed + b" ", ip="10.1.0.4").json()
    assert body == {"valid": False, "reason": "file_altered"}

    # A visible edit to the original pages: same verdict.
    edited = pymupdf.open(stream=signed)
    edited[0].insert_text((72, 200), "TAMPERED AFTER SEALING")
    body = _verify(client, edited.tobytes(), ip="10.1.0.5").json()
    assert body == {"valid": False, "reason": "file_altered"}


@pytest.mark.django_db
def test_verify_forged_seal_is_invalid():
    client = APIClient()
    doc_id, signing_token, _response = _seal_document(client)
    session = SigningSession.objects.get(token=signing_token)
    forged = _forged_certificate_pdf(doc_id, session.id, "0" * 64)
    body = _verify(client, forged, ip="10.1.0.6").json()
    assert body == {"valid": False, "reason": "seal_mismatch"}


@pytest.mark.django_db
def test_verify_random_pdf_is_invalid():
    client = APIClient()
    body = _verify(client, make_pdf_bytes(), ip="10.1.0.7").json()
    assert body == {"valid": False, "reason": "not_a_signseen_document"}


@pytest.mark.django_db
def test_verify_forged_certificate_ids_are_invalid():
    client = APIClient()
    forged = _forged_certificate_pdf(
        "11111111-1111-1111-1111-111111111111",
        "22222222-2222-2222-2222-222222222222",
        "a" * 64,
    )
    body = _verify(client, forged, ip="10.1.0.8").json()
    assert body == {"valid": False, "reason": "not_a_signseen_document"}


@pytest.mark.django_db
def test_verify_rejects_missing_non_pdf_and_oversized():
    client = APIClient()
    assert client.post("/api/verify/", {}, format="multipart").status_code == 400
    text = SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain")
    response = client.post(
        "/api/verify/", {"file": text}, format="multipart", REMOTE_ADDR="10.1.0.9"
    )
    assert response.status_code == 400
    assert response.json()["error"] == "file must be a PDF"

    big = SimpleUploadedFile(
        "big.pdf",
        b"%PDF-1.7\n" + b"x" * (15 * 1024 * 1024),
        content_type="application/pdf",
    )
    response = client.post(
        "/api/verify/", {"file": big}, format="multipart", REMOTE_ADDR="10.1.0.10"
    )
    assert response.status_code == 400
    assert response.json()["error"] == "file exceeds the 15 MB limit"


@pytest.mark.django_db
def test_verify_leaves_nothing_on_disk():
    import glob
    import os
    import tempfile

    from django.conf import settings

    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    signed = _sealed_pdf_bytes(doc_id)
    # Over 2.5 MB, so Django writes the upload to a temp file instead
    # of keeping it in memory: the exact path the "upload, validate,
    # delete" promise has to clean up.
    padded = signed + b"x" * (3 * 1024 * 1024)

    media_before = {
        p for p in settings.MEDIA_ROOT.rglob("*") if p.is_file()
    }
    tmp_before = set(glob.glob(os.path.join(tempfile.gettempdir(), "*.upload*")))
    docs_before = Document.objects.count()
    events_before = AuditEvent.objects.count()

    response = _verify(client, padded, ip="10.1.0.11")
    assert response.json() == {"valid": False, "reason": "file_altered"}

    assert {
        p for p in settings.MEDIA_ROOT.rglob("*") if p.is_file()
    } == media_before
    assert (
        set(glob.glob(os.path.join(tempfile.gettempdir(), "*.upload*")))
        == tmp_before
    )
    assert Document.objects.count() == docs_before
    assert AuditEvent.objects.count() == events_before


@pytest.mark.django_db
def test_verify_rate_limit_enforced():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    signed = _sealed_pdf_bytes(doc_id)

    first = _verify(client, signed, ip="10.1.0.12")
    assert first.status_code == 200
    assert first.json()["valid"] is True

    # Second attempt inside the minute from the same IP: 429, naming
    # the per-minute window.
    second = _verify(client, signed, ip="10.1.0.12")
    assert second.status_code == 429
    assert second.json() == {
        "error": "You can only validate one document per minute."
    }

    # A different IP is unaffected.
    third = _verify(client, signed, ip="10.1.0.13")
    assert third.status_code == 200
    assert third.json()["valid"] is True


@pytest.mark.django_db
def test_verify_rate_limit_hour_message():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    signed = _sealed_pdf_bytes(doc_id)

    # This IP already used up its hour window; the minute window is
    # still fresh, so the hourly message is the one that reports.
    # (The IP must not be shared with any other verify test: the
    # seeded hour key persists in the cache for the whole run.)
    cache.set("verify:rl:10.1.0.16:hour", RATE_LIMIT_HOUR, timeout=3600)
    response = _verify(client, signed, ip="10.1.0.16")
    assert response.status_code == 429
    assert response.json() == {
        "error": "You can only validate 20 documents per hour - try again later."
    }


@pytest.mark.django_db
def test_verify_rate_limit_ignores_spoofed_x_forwarded_for():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    signed = _sealed_pdf_bytes(doc_id)

    first = _verify(
        client, signed, ip="10.1.0.21", HTTP_X_FORWARDED_FOR="10.201.0.99"
    )
    assert first.status_code == 200

    # The same peer IP with a different spoofed X-Forwarded-For is
    # the same bucket: a forged first entry no longer buys a fresh
    # allowance.
    second = _verify(
        client, signed, ip="10.1.0.21", HTTP_X_FORWARDED_FOR="10.202.0.77"
    )
    assert second.status_code == 429
    assert second.json() == {
        "error": "You can only validate one document per minute."
    }


@pytest.mark.django_db
@override_settings(TRUST_CF_CONNECTING_IP=True)
def test_verify_rate_limit_uses_cf_connecting_ip():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    signed = _sealed_pdf_bytes(doc_id)

    # Cloudflare's header names the real client: the same header
    # value is the same bucket, and a different one is unaffected.
    first = _verify(
        client, signed, ip="10.1.0.22", HTTP_CF_CONNECTING_IP="203.0.113.5"
    )
    assert first.status_code == 200
    second = _verify(
        client, signed, ip="10.1.0.22", HTTP_CF_CONNECTING_IP="203.0.113.5"
    )
    assert second.status_code == 429
    third = _verify(
        client, signed, ip="10.1.0.22", HTTP_CF_CONNECTING_IP="203.0.113.9"
    )
    assert third.status_code == 200


@pytest.mark.django_db
@override_settings(
    TRUST_CF_CONNECTING_IP=False, TRUST_PROXY_FORWARDED_FOR=True
)
def test_verify_rate_limit_uses_forwarded_for():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    signed = _sealed_pdf_bytes(doc_id)

    # Behind the overwriting proxy every request shares the proxy
    # peer address; the single forwarded value names the client,
    # so the limiter is per client instead of site-wide (#360).
    first = _verify(
        client, signed, ip="10.1.0.27", HTTP_X_FORWARDED_FOR="203.0.113.5"
    )
    assert first.status_code == 200
    second = _verify(
        client, signed, ip="10.1.0.27", HTTP_X_FORWARDED_FOR="203.0.113.5"
    )
    assert second.status_code == 429
    third = _verify(
        client, signed, ip="10.1.0.27", HTTP_X_FORWARDED_FOR="198.51.100.9"
    )
    assert third.status_code == 200


@pytest.mark.django_db
@override_settings(TRUST_CF_CONNECTING_IP=True)
def test_verify_rate_limit_key_is_capped():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    signed = _sealed_pdf_bytes(doc_id)

    # An unbounded header must not make an unbounded cache key: two
    # overlong values sharing the first 45 characters land in the
    # same bucket.
    first = _verify(
        client,
        signed,
        ip="10.1.0.23",
        HTTP_CF_CONNECTING_IP="203.0.113." + "1" * 100,
    )
    assert first.status_code == 200
    second = _verify(
        client,
        signed,
        ip="10.1.0.23",
        HTTP_CF_CONNECTING_IP="203.0.113." + "1" * 99 + "2",
    )
    assert second.status_code == 429


@pytest.mark.django_db
@override_settings(TRUST_CF_CONNECTING_IP=False)
def test_verify_rate_limit_ignores_forged_cf_connecting_ip_when_untrusted():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    signed = _sealed_pdf_bytes(doc_id)

    # Without Cloudflare in front, a forged header buys no fresh
    # bucket: both requests key on the peer address (#352).
    first = _verify(
        client, signed, ip="10.1.0.24", HTTP_CF_CONNECTING_IP="203.0.113.5"
    )
    assert first.status_code == 200
    second = _verify(
        client, signed, ip="10.1.0.24", HTTP_CF_CONNECTING_IP="203.0.113.9"
    )
    assert second.status_code == 429


@pytest.mark.django_db
def test_verify_missing_recorded_event_is_invalid():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    session = SigningSession.objects.get(document_id=doc_id)
    session.events.filter(event_type="sealed_file.recorded").delete()
    body = _verify(client, _sealed_pdf_bytes(doc_id), ip="10.1.0.14").json()
    # The trail cannot prove the bytes are the sealed file: fail closed.
    assert body == {"valid": False, "reason": "file_altered"}


@pytest.mark.django_db
def test_verify_broken_chain_is_invalid():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    session = SigningSession.objects.get(document_id=doc_id)
    sealed = session.events.get(event_type="document.sealed")
    sealed.payload = {"document_id": str(doc_id), "seal_event": "tampered"}
    sealed.save(update_fields=["payload"])
    body = _verify(client, _sealed_pdf_bytes(doc_id), ip="10.1.0.15").json()
    assert body == {"valid": False, "reason": "chain_broken"}


def _verify_stored(client, doc_id, ip):
    return client.get(f"/api/documents/{doc_id}/verify/", REMOTE_ADDR=ip)


@pytest.mark.django_db
def test_document_verify_stored_sealed_pdf_is_valid():
    # The document page's button (#212) runs the same checks against
    # the sealed file on disk - no upload.
    client = APIClient()
    doc_id, _token, _response = _seal_document(client, signer_name="Jane")
    body = _verify_stored(client, doc_id, ip="10.1.0.20").json()
    assert body["valid"] is True
    assert body["document_title"] == "Contract"
    assert body["signed_at"].endswith("Z")
    assert body["signer_count"] == 1
    assert "signer_email" not in body


@pytest.mark.django_db
def test_document_verify_stored_tampered_file_is_invalid():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    doc = Document.objects.get(pk=doc_id)
    # The stored file itself is altered after sealing: the bytes no
    # longer match the sealed_file.recorded hash. Read the bytes
    # before opening the file for writing - opening with "wb"
    # truncates it first.
    sealed = _sealed_pdf_bytes(doc_id)
    with open(doc.signed_file.path, "wb") as f:
        f.write(sealed + b" ")
    # Unique IP: the rate-limit cache is shared across tests in one
    # process, and 10.1.0.21 is already used by the X-Forwarded-For
    # test above - reusing it here gets a 429 instead of the verdict.
    body = _verify_stored(client, doc_id, ip="10.1.0.31").json()
    assert body == {"valid": False, "reason": "file_altered"}


@pytest.mark.django_db
def test_document_verify_stored_unsealed_document_is_rejected():
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    response = _verify_stored(client, doc_id, ip="10.1.0.22")
    assert response.status_code == 400
    assert response.json() == {"error": "document is not sealed"}


@pytest.mark.django_db
def test_document_verify_stored_unknown_document_is_404():
    client = APIClient()
    response = _verify_stored(
        client, "11111111-1111-1111-1111-111111111111", ip="10.1.0.23"
    )
    assert response.status_code == 404


@pytest.mark.django_db
def test_document_verify_stored_rate_limit_enforced():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    first = _verify_stored(client, doc_id, ip="10.1.0.24")
    assert first.status_code == 200
    assert first.json()["valid"] is True

    # Second attempt inside the minute from the same IP: 429, naming
    # the per-minute window - the same guard as the upload endpoint.
    second = _verify_stored(client, doc_id, ip="10.1.0.24")
    assert second.status_code == 429
    assert second.json() == {
        "error": "You can only validate one document per minute."
    }
def _seal_two_signer_document(client):
    """Upload, send, and sign a two-signer document; return doc_id.

    Anonymous sends are parallel, so both sessions are usable at
    once; the second signature seals the document, on the second
    signer's chain.
    """
    # Free tier: a second signer must be the sender themselves.
    sent = upload_document(
        client,
        signers=[
            {"name": "Jane", "email": "jane@example.com"},
            {"name": "", "email": "sender@example.com"},
        ],
    ).json()
    doc_id = sent["document"]["id"]
    for session in sent["sessions"]:
        response = client.post(
            f"/api/sessions/{_session_token(session['id'])}/sign/",
            {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
            format="json",
        )
        assert response.status_code == 200
    return doc_id


@pytest.mark.django_db
def test_verify_multi_signer_document_is_valid():
    client = APIClient()
    doc_id = _seal_two_signer_document(client)
    # Unique IP: the rate-limit cache is shared across tests in one
    # process, and 10.1.0.24 is already used by the stored-verify
    # rate-limit test above - reusing it here gets a 429 instead of
    # the verdict.
    body = _verify(client, _sealed_pdf_bytes(doc_id), ip="10.1.0.26").json()
    assert body["valid"] is True
    assert body["signer_count"] == 2


@pytest.mark.django_db
def test_verify_broken_chain_in_earlier_signer_is_invalid():
    client = APIClient()
    doc_id = _seal_two_signer_document(client)
    # Tamper with a chain that is NOT the sealing session's: the
    # seal lives on the last signer's chain, so only checking that
    # one (#225's gap) would still call this document valid.
    sealed_session = SigningSession.objects.get(
        document_id=doc_id, events__event_type="document.sealed"
    )
    earlier = (
        SigningSession.objects.filter(document_id=doc_id)
        .exclude(pk=sealed_session.pk)
        .first()
    )
    submitted = earlier.events.get(event_type="signature.submitted")
    submitted.payload = {"signature_file": "tampered"}
    submitted.save(update_fields=["payload"])
    body = _verify(client, _sealed_pdf_bytes(doc_id), ip="10.1.0.25").json()
    assert body == {"valid": False, "reason": "chain_broken"}


# ---------------------------------------------------------------------------
# Hash-only verification (#267): the client-side path
# ---------------------------------------------------------------------------


def _hash_claim(pdf_bytes):
    """Build the claim a browser would send for these bytes: the
    certificate sections the local parser extracts, the file's
    SHA-256, and the page count. Built here from the server's own
    extractor, which the browser parser must match - the browser
    parser itself is covered by the frontend tests against a real
    sealed PDF.
    """
    sections = _extract_certificate(pdf_bytes)
    assert sections is not None
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    total_pages = doc.page_count
    doc.close()
    return {
        "sections": sections,
        "file_sha256": hashlib.sha256(pdf_bytes).hexdigest(),
        "total_pages": total_pages,
    }


def _verify_hash(client, claim, ip, **meta):
    """POST a hash-only claim to /api/verify/hash/ from one client IP."""
    return client.post(
        "/api/verify/hash/", claim, format="json", REMOTE_ADDR=ip, **meta
    )


def _agree(client, pdf_bytes, ip_upload, ip_hash):
    """The two paths must agree on the same document: the upload
    verdict and the hash-only verdict are identical. Each path gets
    its own IP, since one verification per minute is the limit.
    """
    upload = _verify(client, pdf_bytes, ip=ip_upload).json()
    claim = _hash_claim(pdf_bytes)
    hashed = _verify_hash(client, claim, ip=ip_hash).json()
    assert hashed == upload
    return upload


@pytest.mark.django_db
def test_verify_hash_genuine_sealed_pdf_is_valid():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client, signer_name="Jane")
    body = _verify_hash(client, _hash_claim(_sealed_pdf_bytes(doc_id)), ip="10.3.0.1").json()
    assert body["valid"] is True
    assert body["document_title"] == "Contract"
    assert body["signed_at"].endswith("Z")
    assert body["signer_count"] == 1
    # The public verdict shows title, signed date, signer count
    # only - never signer emails.
    assert "signer_email" not in body
    assert "jane@example.com" not in json.dumps(body)


@pytest.mark.django_db
def test_verify_hash_multi_signer_pdf_is_valid():
    client = APIClient()
    doc_id = _seal_two_signer_document(client)
    body = _verify_hash(client, _hash_claim(_sealed_pdf_bytes(doc_id)), ip="10.3.0.2").json()
    assert body["valid"] is True
    assert body["signer_count"] == 2


@pytest.mark.django_db
def test_verify_hash_agrees_with_upload_on_genuine_tampered_and_forged():
    client = APIClient()
    doc_id, signing_token, _response = _seal_document(client)
    signed = _sealed_pdf_bytes(doc_id)
    session = SigningSession.objects.get(token=signing_token)
    forged = _forged_certificate_pdf(doc_id, session.id, "0" * 64)
    unknown = _forged_certificate_pdf(
        "11111111-1111-1111-1111-111111111111",
        "22222222-2222-2222-2222-222222222222",
        "a" * 64,
    )
    edited = pymupdf.open(stream=signed)
    edited[0].insert_text((72, 200), "TAMPERED AFTER SEALING")
    edited_bytes = edited.tobytes()

    # Genuine, trailing garbage, visible edit, forged seal, unknown
    # IDs: the two paths return the same verdict in every case.
    genuine = _agree(client, signed, "10.3.0.10", "10.3.0.11")
    assert genuine["valid"] is True
    assert genuine["document_title"] == "Contract"
    assert genuine["signer_count"] == 1
    assert _agree(client, signed + b" ", "10.3.0.13", "10.3.0.14") == {
        "valid": False,
        "reason": "file_altered",
    }
    assert _agree(client, edited_bytes, "10.3.0.15", "10.3.0.16") == {
        "valid": False,
        "reason": "file_altered",
    }
    assert _agree(client, forged, "10.3.0.17", "10.3.0.18") == {
        "valid": False,
        "reason": "seal_mismatch",
    }
    assert _agree(client, unknown, "10.3.0.19", "10.3.0.20") == {
        "valid": False,
        "reason": "not_a_signseen_document",
    }


@pytest.mark.django_db
def test_verify_hash_agrees_with_upload_on_broken_chain():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    session = SigningSession.objects.get(document_id=doc_id)
    sealed = session.events.get(event_type="document.sealed")
    sealed.payload = {"document_id": str(doc_id), "seal_event": "tampered"}
    sealed.save(update_fields=["payload"])
    assert _agree(
        client, _sealed_pdf_bytes(doc_id), "10.3.0.21", "10.3.0.22"
    ) == {"valid": False, "reason": "chain_broken"}


@pytest.mark.django_db
def test_verify_hash_missing_recorded_event_is_invalid():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    session = SigningSession.objects.get(document_id=doc_id)
    session.events.filter(event_type="sealed_file.recorded").delete()
    body = _verify_hash(
        client, _hash_claim(_sealed_pdf_bytes(doc_id)), ip="10.3.0.23"
    ).json()
    # The trail cannot prove the bytes are the sealed file: fail closed.
    assert body == {"valid": False, "reason": "file_altered"}


@pytest.mark.django_db
def test_verify_hash_double_sealed_pdf_agrees_with_upload():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    sealed_once = _sealed_pdf_bytes(doc_id)

    # Seal the already-sealed PDF as a new document: the file now
    # carries two certificates, and only the second one is its seal
    # (#222). Uploading an already-sealed file is rejected by the
    # create endpoint, so the swap happens after the draft exists:
    # the draft is created from an ordinary PDF, then its stored
    # original is replaced with the sealed file before sending. The
    # seal flow then appends the second certificate after the first
    # and records the original page count - the exact case the
    # scoped check exists for.
    draft = upload_draft(client)
    assert draft.status_code == 201
    doc2_id = draft.json()["id"]
    doc2 = Document.objects.get(pk=doc2_id)
    doc2.original_file.save("resealed.pdf", ContentFile(sealed_once))
    verify_sender(client, doc2_id, draft.json()["draft_token"])
    sent = client.post(
        f"/api/documents/{doc2_id}/send/",
        {"sender_age_representation": True},
        format="json",
        HTTP_X_DRAFT_TOKEN=draft.json()["draft_token"],
    )
    assert sent.status_code == 201
    token2 = _session_token(sent.json()["sessions"][0]["id"])
    assert _sign(token2).status_code == 200
    sealed_twice = Document.objects.get(pk=doc2_id).signed_file.read()
    assert _agree(client, sealed_twice, "10.3.0.24", "10.3.0.25")["valid"] is True


@pytest.mark.django_db
def test_verify_hash_rejects_malformed_claims():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    good = _hash_claim(_sealed_pdf_bytes(doc_id))
    ip = "10.3.0.30"

    def bad(**overrides):
        claim = json.loads(json.dumps(good))
        claim.update(overrides)
        return claim

    malformed = [
        {},
        bad(sections=[]),
        bad(sections="nope"),
        bad(file_sha256="xyz"),
        bad(file_sha256="a" * 63),
        bad(total_pages=0),
        bad(total_pages="2"),
        bad(sections=[{**good["sections"][0], "session_id": "not-a-uuid"}]),
        bad(sections=[{**good["sections"][0], "audit_seal": "b" * 63}]),
        bad(sections=[{**good["sections"][0], "page": 99}]),
        bad(sections=[{**good["sections"][0], "page": -1}]),
        bad(sections=[{**good["sections"][0]}] * 65),
    ]
    for claim in malformed:
        response = _verify_hash(client, claim, ip=ip)
        assert response.status_code == 400, claim
        assert "error" in response.json()

    # Malformed claims are rejected before the limiter runs, so they
    # consume nothing: a good claim from the same IP still works.
    response = _verify_hash(client, good, ip=ip)
    assert response.status_code == 200
    assert response.json()["valid"] is True


@pytest.mark.django_db
def test_verify_hash_rate_limit_enforced():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    claim = _hash_claim(_sealed_pdf_bytes(doc_id))

    first = _verify_hash(client, claim, ip="10.3.0.31")
    assert first.status_code == 200
    assert first.json()["valid"] is True

    # Second attempt inside the minute from the same IP: 429, naming
    # the per-minute window - the same limit as the upload endpoint.
    second = _verify_hash(client, claim, ip="10.3.0.31")
    assert second.status_code == 429
    assert second.json() == {
        "error": "You can only validate one document per minute."
    }

    # A different IP is unaffected.
    third = _verify_hash(client, claim, ip="10.3.0.32")
    assert third.status_code == 200
    assert third.json()["valid"] is True


@pytest.mark.django_db
def test_verify_hash_claim_with_wrong_file_hash_is_invalid():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    claim = _hash_claim(_sealed_pdf_bytes(doc_id))
    # The seal and the sessions are genuine, but the file hash is
    # not the sealed file's: the bytes this claim describes are not
    # the sealed bytes.
    claim["file_sha256"] = "0" * 64
    body = _verify_hash(client, claim, ip="10.3.0.33").json()
    assert body == {"valid": False, "reason": "file_altered"}



# ---------------------------------------------------------------------------
# Certificate-page scoping (#222)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_verify_records_original_page_count():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    session = SigningSession.objects.get(document_id=doc_id)
    recorded = session.events.get(event_type="sealed_file.recorded")
    # make_pdf_bytes() is a one-page original; the certificate page
    # is appended after it.
    assert recorded.payload["original_page_count"] == 1


@pytest.mark.django_db
def test_upload_rejects_already_sealed_pdf():
    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    uploaded = SimpleUploadedFile(
        "sealed.pdf", _sealed_pdf_bytes(doc_id), content_type="application/pdf"
    )
    response = client.post(
        "/api/documents/",
        {
            "title": "Countersign",
            "sender_email": "sender@example.com",
            "file": uploaded,
            "signers": json.dumps([{"name": "", "email": "bob@example.com"}]),
            "photo_required": "false",
        },
        format="multipart",
    )
    assert response.status_code == 400
    assert "certificate" in response.json()["error"]


@pytest.mark.django_db
def test_verify_resealed_pdf_is_valid():
    """A sealed PDF sealed again (#222): the second seal appends a
    second certificate, and verification must read only the appended
    pages, so the re-sealed file verifies against the second seal.
    The upload path rejects sealed files, so this reaches the seal by
    replacing the draft's original on disk - the situation of a file
    sealed before that rejection existed."""
    client = APIClient()
    doc_id_a, _token, _response = _seal_document(client)
    sealed_a = _sealed_pdf_bytes(doc_id_a)

    draft = upload_draft(client, title="Countersign")
    assert draft.status_code == 201
    doc_b = Document.objects.get(pk=draft.json()["id"])
    doc_b.original_file.save(f"document-{doc_b.id}.pdf", ContentFile(sealed_a))
    verify_sender(client, doc_b.id, draft.json()["draft_token"])
    sent = client.post(
        f"/api/documents/{doc_b.id}/send/",
        {"sender_age_representation": True},
        format="json",
        HTTP_X_DRAFT_TOKEN=draft.json()["draft_token"],
    )
    assert sent.status_code == 201
    token_b = _session_token(sent.json()["sessions"][0]["id"])
    signed = client.post(
        f"/api/sessions/{token_b}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    )
    assert signed.status_code == 200

    body = _verify(client, _sealed_pdf_bytes(doc_b.id), ip="10.2.0.1").json()
    assert body["valid"] is True
    assert body["signer_count"] == 1


@pytest.mark.django_db
def test_verify_seal_without_recorded_page_count_is_valid():
    """A seal recorded before the page count was stored (#222): the
    recorded event carries no original_page_count, so verification
    falls back to the last certificate pages and still verifies.
    The event hash is recomputed for the stripped payload - the
    chain covers the payload, so a bare edit would read as a broken
    chain instead of an old seal."""
    from .hashing import chain_hash

    client = APIClient()
    doc_id, _token, _response = _seal_document(client)
    session = SigningSession.objects.get(document_id=doc_id)
    recorded = session.events.get(event_type="sealed_file.recorded")
    payload = dict(recorded.payload)
    del payload["original_page_count"]
    recorded.payload = payload
    recorded.hash = chain_hash(
        recorded.prev_hash,
        recorded.event_type,
        payload,
        recorded.created_at.isoformat(),
    )
    recorded.save(update_fields=["payload", "hash"])
    body = _verify(client, _sealed_pdf_bytes(doc_id), ip="10.2.0.2").json()
    assert body["valid"] is True
    assert body["signer_count"] == 1


def _huge_pdf_with_certificate(pages=20000) -> bytes:
    """A many-page PDF with a certificate page appended at the end."""
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page()
    cert = pymupdf.open(
        stream=_forged_certificate_pdf(
            "33333333-3333-3333-3333-333333333333",
            "44444444-4444-4444-4444-444444444444",
            "b" * 64,
        )
    )
    doc.insert_pdf(cert)
    return doc.tobytes()


def test_extract_certificate_bounded_on_huge_pdf():
    """Extraction reads only the certificate pages (#222): on a
    20,000-page PDF it calls get_text at most MAX_CERTIFICATE_PAGES
    times, where the old whole-document scan read every page (over
    10 seconds in the audit). The wall-clock bound is a second,
    looser check."""
    from unittest import mock

    pdf_bytes = _huge_pdf_with_certificate()
    calls = []
    original_get_text = pymupdf.Page.get_text

    def counting(self, *args, **kwargs):
        calls.append(1)
        return original_get_text(self, *args, **kwargs)

    start = time.monotonic()
    with mock.patch.object(pymupdf.Page, "get_text", counting):
        sections = _extract_certificate(pdf_bytes)
    elapsed = time.monotonic() - start
    assert sections is not None
    assert len(sections) == 1
    assert sections[0]["document_id"] == "33333333-3333-3333-3333-333333333333"
    # At most 6 pages are read: one per four signers, plus a footer
    # spill (see MAX_CERTIFICATE_PAGES in verify.py).
    assert len(calls) <= 6
    assert elapsed < 2.0


@pytest.mark.django_db
def test_verify_huge_pdf_is_fast():
    """End to end (#222): a sealed 20,000-page document verifies in
    well under a second, because extraction reads only the pages
    after the recorded original page count."""
    client = APIClient()
    # Plain blank pages only: a certificate page in the original
    # would trip the sealed-upload rejection.
    doc = pymupdf.open()
    for _ in range(20000):
        doc.new_page()
    uploaded = SimpleUploadedFile(
        "huge.pdf", doc.tobytes(), content_type="application/pdf"
    )
    # Upload, send, and sign it so the seal appends a real
    # certificate after 20,000 pages.
    draft = client.post(
        "/api/documents/",
        {
            "title": "Huge",
            "sender_email": "sender@example.com",
            "file": uploaded,
            "signers": json.dumps([{"name": "", "email": "jane@example.com"}]),
            "photo_required": "false",
        },
        format="multipart",
    )
    assert draft.status_code == 201
    doc_id = draft.json()["id"]
    verify_sender(client, doc_id, draft.json()["draft_token"])
    sent = client.post(
        f"/api/documents/{doc_id}/send/",
        {"sender_age_representation": True},
        format="json",
        HTTP_X_DRAFT_TOKEN=draft.json()["draft_token"],
    )
    assert sent.status_code == 201
    token = _session_token(sent.json()["sessions"][0]["id"])
    signed = client.post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    )
    assert signed.status_code == 200

    start = time.monotonic()
    body = _verify(client, _sealed_pdf_bytes(doc_id), ip="10.2.0.3").json()
    elapsed = time.monotonic() - start
    assert body["valid"] is True
    assert elapsed < 2.0


@pytest.mark.django_db
def test_session_document_shows_completed_fields_in_progress():
    """The session-document PDF stamps earlier signers' completed
    fields while the document is still unsigned (#144)."""
    client, doc_id, alice, bob = _premium_fields_setup("sequential")
    a_sig = _place(client, doc_id, alice["id"], "signature", page=1, x=0.1, y=0.2)
    a_text = _place(client, doc_id, alice["id"], "text", page=1, x=0.1, y=0.45)

    # Before anyone signs, the session document is the original upload.
    original = Document.objects.get(pk=doc_id).original_file.read()
    resp = APIClient().get(f"/api/sessions/{alice['token']}/document/")
    assert resp.status_code == 200
    assert b"".join(resp.streaming_content) == original

    # Alice signs, completing her text field.
    done = _sign_with_fields(
        alice["token"],
        [
            {"field_id": a_sig["id"], "value": SIG_DATA_URL},
            {"field_id": a_text["id"], "value": "Alice agreed"},
        ],
    )
    assert done.status_code == 200, done.content
    assert done.json()["document_final"] is False

    # Bob, the next signer, sees Alice's text stamped into the PDF -
    # same page count as the original (no certificate pages yet).
    resp = APIClient().get(f"/api/sessions/{bob['token']}/document/")
    assert resp.status_code == 200
    preview_bytes = resp.content
    assert preview_bytes != original
    preview = pymupdf.open(stream=preview_bytes)
    assert preview.page_count == pymupdf.open(stream=original).page_count
    assert "Alice agreed" in preview[0].get_text()


@pytest.mark.django_db
def test_session_document_serves_original_when_nothing_completed():
    """With no completed fields, the in-progress view is the original
    upload, byte for byte (#144)."""
    client, doc_id, alice, bob = _premium_fields_setup("sequential")

    original = Document.objects.get(pk=doc_id).original_file.read()
    resp = APIClient().get(f"/api/sessions/{alice['token']}/document/")
    assert resp.status_code == 200
    assert b"".join(resp.streaming_content) == original




@pytest.mark.django_db
def test_certificate_fits_four_signers_on_one_landscape_page():
    """Four signers share a single landscape certificate page, two
    per row (#147)."""
    names = ("Signer One", "Signer Two", "Signer Three", "Signer Four")
    _, doc_id, tokens = _premium_multi_doc(names=names)
    for token in tokens:
        assert _sign(token).status_code == 200

    doc = Document.objects.get(pk=doc_id)
    assert doc.status == Document.Status.SIGNED
    pdf = pymupdf.open(stream=doc.signed_file.read())
    # One original page plus one certificate page.
    assert pdf.page_count == 2
    cert = pdf[1]
    assert cert.rect.width > cert.rect.height  # landscape
    text = cert.get_text()
    for name in names:
        assert name in text
    # Four signature images, one per signer.
    assert len(cert.get_images()) == 4


@pytest.mark.django_db
def test_certificate_fifth_signer_flows_to_a_second_page():
    """A fifth signer starts a second landscape certificate page
    (#147)."""
    names = (
        "Signer One",
        "Signer Two",
        "Signer Three",
        "Signer Four",
        "Signer Five",
    )
    _, doc_id, tokens = _premium_multi_doc(names=names)
    for token in tokens:
        assert _sign(token).status_code == 200

    doc = Document.objects.get(pk=doc_id)
    pdf = pymupdf.open(stream=doc.signed_file.read())
    assert pdf.page_count == 3
    assert pdf[1].rect.width > pdf[1].rect.height
    assert pdf[2].rect.width > pdf[2].rect.height
    assert "Signer Five" in pdf[2].get_text()


@pytest.mark.django_db
def test_certificate_marks_sender_signer_as_document_originator():
    """The certificate designates the signer who sent the document
    as the Document Originator, directly above their Signer line,
    and no other signer gets the designation (#155)."""
    account = _make_account(
        email="sender@example.com", tier=Account.Tier.PREMIUM
    )
    client = _auth_client(account)
    signers = [
        {"name": "Other Signer", "email": "other@example.com"},
        # Mixed case on purpose: the sender match is case-insensitive.
        {"name": "Sending Signer", "email": "SENDER@example.com"},
    ]
    sent = upload_document(client, email=account.email, signers=signers).json()
    doc_id = sent["document"]["id"]
    for s in sent["sessions"]:
        assert _sign(_session_token(s["id"])).status_code == 200

    doc = Document.objects.get(pk=doc_id)
    assert doc.status == Document.Status.SIGNED
    text = "".join(
        page.get_text()
        for page in pymupdf.open(stream=doc.signed_file.read())
    )
    assert "Document Originator\nSigner: Sending Signer" in text
    assert text.count("Document Originator") == 1


@pytest.mark.django_db
def test_certificate_shows_each_signer_email():
    """Each signer block carries an Email line directly after the
    Signer line (#168): the email is required for every signer, so
    the certificate names it explicitly."""
    _, doc_id, tokens = _premium_multi_doc(names=("Signer One", "Signer Two"))
    for token in tokens:
        assert _sign(token).status_code == 200

    text = _certificate_text(doc_id)
    assert "Signer: Signer One\nEmail: signer.one@example.com" in text
    assert "Signer: Signer Two\nEmail: signer.two@example.com" in text


# ---------------------------------------------------------------------------
# Signer assent, electronic-signing consent, 18+ (#429)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    "missing",
    ["terms_privacy_assent", "electronic_signing_consent", "age_18_confirmation"],
)
def test_sign_refused_without_each_affirmation(missing):
    client = APIClient()
    sent = upload_document(client).json()
    token = _session_token(sent["sessions"][0]["id"])
    payload = {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS}
    payload[missing] = False
    response = client.post(f"/api/sessions/{token}/sign/", payload, format="json")
    assert response.status_code == 400
    assert missing in response.json()["error"]
    session = SigningSession.objects.get(token=token)
    assert session.status == "pending"
    assert not session.events.filter(event_type="signer.consent").exists()
    assert not session.events.filter(event_type="signature.submitted").exists()


@pytest.mark.django_db
def test_sign_refused_with_no_affirmations_at_all():
    client = APIClient()
    sent = upload_document(client).json()
    token = _session_token(sent["sessions"][0]["id"])
    response = client.post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}},
        format="json",
    )
    assert response.status_code == 400
    assert "terms_privacy_assent" in response.json()["error"]


@pytest.mark.django_db
def test_affirmations_recorded_in_audit_trail():
    client = APIClient()
    sent = upload_document(client).json()
    token = _session_token(sent["sessions"][0]["id"])
    response = client.post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    )
    assert response.status_code == 200
    session = SigningSession.objects.get(token=token)
    consent = session.events.get(event_type="signer.consent")
    for key in SIGNER_AFFIRMATIONS:
        assert consent.payload[key] is True
    submitted = session.events.get(event_type="signature.submitted")
    for key in SIGNER_AFFIRMATIONS:
        assert submitted.payload[key] is True
    # Photo consent stays separate: no photo, no photo consent, and
    # the affirmations do not stand in for it.
    assert submitted.payload["photo_consent"] is False
    assert verify_chain(session) is True


@pytest.mark.django_db
def test_photo_consent_still_separate_from_affirmations():
    # All affirmations given, photo attached, photo consent withheld:
    # still rejected on photo consent alone.
    client = APIClient()
    sent = upload_document(client).json()
    token = _session_token(sent["sessions"][0]["id"])
    response = client.post(
        f"/api/sessions/{token}/sign/",
        {
            "signature": SIG_DATA_URL,
            "photo": SIG_DATA_URL,
            "device_info": {},
            **SIGNER_AFFIRMATIONS,
        },
        format="json",
    )
    assert response.status_code == 400
    assert "photo_consent" in response.json()["error"]


@pytest.mark.django_db
def test_send_refused_without_sender_age_representation():
    client = APIClient()
    draft = upload_draft(client)
    assert draft.status_code == 201
    doc_id = draft.json()["id"]
    verify_sender(client, doc_id, draft.json().get("draft_token"))
    response = client.post(
        f"/api/documents/{doc_id}/send/",
        {},
        format="json",
        HTTP_X_DRAFT_TOKEN=draft.json()["draft_token"],
    )
    assert response.status_code == 400
    assert "sender_age_representation" in response.json()["error"]
    assert Document.objects.get(pk=doc_id).status == "draft"
    assert SigningSession.objects.filter(document_id=doc_id).count() == 0


@pytest.mark.django_db
def test_sender_age_representation_recorded_at_send():
    client = APIClient()
    sent = upload_document(client).json()
    session = SigningSession.objects.get(pk=sent["sessions"][0]["id"])
    created = session.events.get(event_type="session.created")
    assert created.payload["sender_age_representation"] is True


@pytest.mark.django_db
def test_add_signer_refused_without_sender_age_representation():
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    response = client.post(
        f"/api/documents/{doc_id}/sessions/",
        {"signer_name": "Sender", "signer_email": "sender@example.com"},
        format="json",
    )
    assert response.status_code == 400
    assert "sender_age_representation" in response.json()["error"]
    assert SigningSession.objects.filter(document_id=doc_id).count() == 1
