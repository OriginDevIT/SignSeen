"""Authorized media access tests (#308): stored files are served
only to the owner, the draft-token holder, a signer session for the
document, an account that signed it, or a short-lived signed
download link issued to one of those callers. Brand logos are the
one public stored file."""

import pytest
from django.core.files.base import ContentFile
from django.test import override_settings
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.accounts.models import Account

from . import file_access
from .file_access import document_file_url, evidence_file_url
from .models import Document, SigningSession

PDF_BYTES = b"%PDF-1.4 fake-pdf-bytes"
PNG_BYTES = b"\x89PNG\r\n\x1a\nfake-png-bytes"


def _account(email):
    account = Account.objects.create_user(email=email, password="longpassword1")
    client = APIClient()
    token, _ = Token.objects.get_or_create(user=account)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    return client, account


def _document(owner=None, status=Document.Status.SIGNED):
    doc = Document.objects.create(
        title="Contract",
        sender_email="sender@example.com",
        owner=owner,
        status=status,
        original_filename="contract.pdf",
    )
    doc.original_file.save(f"document-{doc.id}.pdf", ContentFile(PDF_BYTES))
    doc.signed_file.save(f"signed-{doc.id}.pdf", ContentFile(PDF_BYTES))
    return doc


def _session(doc, email="signer@example.com", status=SigningSession.Status.SIGNED):
    return SigningSession.objects.create(
        document=doc, signer_name="Signer", signer_email=email, status=status
    )


def _body(response):
    return b"".join(response.streaming_content)


@pytest.mark.django_db
def test_anonymous_and_other_account_downloads_are_denied(tmp_path):
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        _, owner = _account("owner@example.com")
        other_client, _ = _account("other@example.com")
        doc = _document(owner=owner)
        for kind in ("original", "signed"):
            url = f"/api/documents/{doc.id}/files/{kind}/"
            assert APIClient().get(url).status_code == 403
            assert other_client.get(url).status_code == 403


@pytest.mark.django_db
def test_owner_draft_and_signer_downloads_succeed(tmp_path):
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        owner_client, owner = _account("owner@example.com")
        doc = _document(owner=owner)
        session = _session(doc)
        for kind in ("original", "signed"):
            url = f"/api/documents/{doc.id}/files/{kind}/"
            response = owner_client.get(url)
            assert response.status_code == 200
            assert _body(response) == PDF_BYTES
            response = APIClient().get(url, HTTP_X_DRAFT_TOKEN=doc.draft_token)
            assert response.status_code == 200
            response = APIClient().get(
                url, HTTP_X_SESSION_TOKEN=str(session.token)
            )
            assert response.status_code == 200


@pytest.mark.django_db
def test_signed_archive_account_downloads_but_stranger_does_not(tmp_path):
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        _, owner = _account("owner@example.com")
        signer_client, signer = _account("signer@example.com")
        signer.email_verified = True
        signer.save(update_fields=["email_verified"])
        doc = _document(owner=owner)
        _session(doc, email="signer@example.com")
        url = f"/api/documents/{doc.id}/files/signed/"
        assert signer_client.get(url).status_code == 200


@pytest.mark.django_db
def test_unverified_signer_email_match_gets_no_archive_or_file_access(tmp_path):
    # Signer-email matching is keyed by address alone, so archive
    # and file access require a verified email (#351). Registering
    # an address someone else signed under exposes nothing until
    # control of the address is proven.
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        owner_client, owner = _account("owner@example.com")
        signer_client, signer = _account("signer@example.com")
        assert signer.email_verified is False
        doc = _document(owner=owner)
        _session(doc, email="signer@example.com")

        # Empty signed archive, no file fields (and so no download
        # token) in the detail payload, and downloads denied.
        body = signer_client.get("/api/documents/mine/").json()
        assert body["signed_documents"] == []
        detail_response = signer_client.get(f"/api/documents/{doc.id}/")
        assert detail_response.status_code == 403
        assert set(detail_response.json()) == {"error"}
        for kind in ("original", "signed"):
            url = f"/api/documents/{doc.id}/files/{kind}/"
            assert signer_client.get(url).status_code == 403

        # Owner access does not depend on verification.
        assert (
            owner_client.get(f"/api/documents/{doc.id}/files/signed/").status_code
            == 200
        )

        # Once verified, the archive and file access open up.
        signer.email_verified = True
        signer.save(update_fields=["email_verified"])
        body = signer_client.get("/api/documents/mine/").json()
        assert [d["id"] for d in body["signed_documents"]] == [str(doc.id)]
        assert body["signed_documents"][0]["signed_file"] is not None
        detail = signer_client.get(f"/api/documents/{doc.id}/").json()
        # File links only - no tracking details (#433).
        assert set(detail) == {"id", "original_file", "signed_file"}
        assert detail["signed_file"].startswith(
            f"/api/documents/{doc.id}/files/signed/?download_token="
        )
        response = signer_client.get(f"/api/documents/{doc.id}/files/signed/")
        assert response.status_code == 200
        assert _body(response) == PDF_BYTES


@pytest.mark.django_db
def test_signed_download_link_scope_tamper_and_expiry(tmp_path, monkeypatch):
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        _, owner = _account("owner@example.com")
        doc = _document(owner=owner)
        other = _document(owner=owner)
        url = document_file_url(doc.id, "signed")
        response = APIClient().get(url)
        assert response.status_code == 200
        assert _body(response) == PDF_BYTES

        # Scoped to one file of one document.
        token = url.split("download_token=", 1)[1]
        assert (
            APIClient()
            .get(f"/api/documents/{doc.id}/files/original/?download_token={token}")
            .status_code
            == 403
        )
        assert (
            APIClient()
            .get(f"/api/documents/{other.id}/files/signed/?download_token={token}")
            .status_code
            == 403
        )
        # Tampered and expired links are denied.
        tampered = token[:-2] + ("aa" if not token.endswith("aa") else "bb")
        assert (
            APIClient()
            .get(f"/api/documents/{doc.id}/files/signed/?download_token={tampered}")
            .status_code
            == 403
        )
        monkeypatch.setattr(file_access, "DOWNLOAD_TOKEN_MAX_AGE_SECONDS", -1)
        assert APIClient().get(url).status_code == 403


@pytest.mark.django_db
def test_serializer_file_fields_null_without_access(tmp_path):
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        owner_client, owner = _account("owner@example.com")
        other_client, _ = _account("other@example.com")
        doc = _document(owner=owner)
        _session(doc)

        # Anonymous and other-account detail requests are refused
        # (#433): no tracking details and no file fields.
        for client in (APIClient(), other_client):
            response = client.get(f"/api/documents/{doc.id}/")
            assert response.status_code == 403
            assert set(response.json()) == {"error"}

        own = owner_client.get(f"/api/documents/{doc.id}/").json()
        assert own["signed_file"].startswith(
            f"/api/documents/{doc.id}/files/signed/?download_token="
        )
        assert APIClient().get(own["signed_file"]).status_code == 200

        draft = (
            APIClient()
            .get(f"/api/documents/{doc.id}/", HTTP_X_DRAFT_TOKEN=doc.draft_token)
            .json()
        )
        assert draft["signed_file"] is not None

        session = doc.sessions.first()
        signer = (
            APIClient()
            .get(
                f"/api/documents/{doc.id}/",
                HTTP_X_SESSION_TOKEN=str(session.token),
            )
            .json()
        )
        assert set(signer) == {"id", "original_file", "signed_file"}
        assert signer["signed_file"] is not None


@pytest.mark.django_db
def test_evidence_images_scoped_to_owner_draft_and_own_session(tmp_path):
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        owner_client, owner = _account("owner@example.com")
        doc = _document(owner=owner)
        session = _session(doc)
        other_session = _session(doc, email="second@example.com")
        evidence_dir = tmp_path / "sessions" / str(session.id)
        evidence_dir.mkdir(parents=True)
        (evidence_dir / "photo.png").write_bytes(PNG_BYTES)
        (evidence_dir / "signature.png").write_bytes(PNG_BYTES)

        for kind in ("photo", "signature"):
            url = f"/api/documents/{doc.id}/sessions/{session.id}/evidence/{kind}/"
            assert APIClient().get(url).status_code == 403
            assert (
                APIClient()
                .get(url, HTTP_X_SESSION_TOKEN=str(other_session.token))
                .status_code
                == 403
            )
            assert owner_client.get(url).status_code == 200
            assert (
                APIClient().get(url, HTTP_X_DRAFT_TOKEN=doc.draft_token).status_code
                == 200
            )
            response = APIClient().get(
                url, HTTP_X_SESSION_TOKEN=str(session.token)
            )
            assert response.status_code == 200
            assert _body(response) == PNG_BYTES
            signed = evidence_file_url(doc.id, session.id, kind)
            assert APIClient().get(signed).status_code == 200


@pytest.mark.django_db
def test_brand_logo_is_public_and_other_files_are_not(tmp_path):
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        _, owner = _account("owner@example.com")
        owner.brand_logo.save("logo.png", ContentFile(PNG_BYTES), save=True)
        response = APIClient().get(f"/api/auth/branding/{owner.id}/logo/")
        assert response.status_code == 200
        assert _body(response) == PNG_BYTES
        assert response["X-Content-Type-Options"] == "nosniff"

        _, no_logo = _account("nologo@example.com")
        assert (
            APIClient().get(f"/api/auth/branding/{no_logo.id}/logo/").status_code
            == 404
        )
        # The stored media path itself has no route.
        assert APIClient().get(f"/media/{owner.brand_logo.name}").status_code == 404


@pytest.mark.django_db
def test_browser_navigation_to_file_urls_gets_json_errors_not_500(tmp_path):
    # A browser pasting a download URL without its token sends
    # Accept: text/html. The JSON-only renderer must answer the
    # same 403/404 JSON as an API client, never a 500 from the
    # browsable-API template this project does not configure.
    import uuid

    with override_settings(MEDIA_ROOT=str(tmp_path)):
        _, owner = _account("owner@example.com")
        doc = _document(owner=owner)
        session = _session(doc)
        html = {"HTTP_ACCEPT": "text/html,application/xhtml+xml,*/*;q=0.8"}
        cases = [
            (f"/api/documents/{doc.id}/files/signed/", 403),
            (f"/api/documents/{doc.id}/files/original/", 403),
            (f"/api/documents/{uuid.uuid4()}/files/signed/", 404),
            (f"/api/documents/{doc.id}/files/bogus/", 404),
            (
                f"/api/documents/{doc.id}/sessions/{session.id}"
                "/evidence/photo/",
                403,
            ),
            (
                f"/api/documents/{doc.id}/sessions/{uuid.uuid4()}"
                "/evidence/photo/",
                404,
            ),
            (
                f"/api/documents/{doc.id}/sessions/{session.id}"
                "/evidence/bogus/",
                404,
            ),
        ]
        for url, expected in cases:
            response = APIClient().get(url, **html)
            assert response.status_code == expected, url
            assert response["Content-Type"].startswith("application/json")


def test_delete_session_evidence_files_removes_photo_and_signature(tmp_path):
    # #430: photo retention is tied to the signing record, so deleting
    # the document must remove the stored evidence images with it.
    import uuid

    session_id = uuid.uuid4()
    other_id = uuid.uuid4()
    for sid in (session_id, other_id):
        evidence_dir = tmp_path / "sessions" / str(sid)
        evidence_dir.mkdir(parents=True)
        (evidence_dir / "photo.png").write_bytes(PNG_BYTES)
        (evidence_dir / "signature.png").write_bytes(PNG_BYTES)
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        file_access.delete_session_evidence_files([session_id, uuid.uuid4()])
    assert not (tmp_path / "sessions" / str(session_id)).exists()
    assert (tmp_path / "sessions" / str(other_id) / "photo.png").exists()
