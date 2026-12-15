"""Document detail privacy tests (#433): tracking details are
sender-only. Anonymous and other-account callers get a generic 403
with no title, status, dates, or signer details; the owner and
draft-token holder keep the full payload; a signer session token
gets file links only. Signer sealed-copy emails carry no tracking
link; the sender copy keeps it."""

import json

import pytest
from django.core.files.base import ContentFile
from django.core import mail
from django.test import override_settings
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.accounts.models import Account

from .models import Document, SigningSession
from .notifications import send_sealed_notifications, send_signer_copy

PDF_BYTES = b"%PDF-1.4 fake-pdf-bytes"
PRIVATE_KEYS = {
    "sender_email",
    "signer_list",
    "source",
    "source_url",
    "original_filename",
    "original_file",
    "signed_file",
    "signing_url",
    "draft_token",
}


def _account(email):
    account = Account.objects.create_user(email=email, password="longpassword1")
    client = APIClient()
    token, _ = Token.objects.get_or_create(user=account)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    return client, account


def _document(owner):
    doc = Document.objects.create(
        title="Contract",
        sender_email="sender@example.com",
        owner=owner,
        status=Document.Status.SIGNED,
        source=Document.Source.URL,
        source_url="https://example.com/private-source",
        original_filename="contract.pdf",
        signer_list=[{"name": "Signer", "email": "signer@example.com"}],
    )
    doc.original_file.save(f"document-{doc.id}.pdf", ContentFile(PDF_BYTES))
    doc.signed_file.save(f"signed-{doc.id}.pdf", ContentFile(PDF_BYTES))
    session = SigningSession.objects.create(
        document=doc,
        signer_name="Signer",
        signer_email="signer@example.com",
        status=SigningSession.Status.SIGNED,
    )
    return doc, session


@pytest.mark.django_db
def test_anonymous_and_other_account_get_no_tracking_details(tmp_path):
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        _, owner = _account("owner@example.com")
        other_client, _ = _account("other@example.com")
        doc, _ = _document(owner)

        for client in (APIClient(), other_client):
            response = client.get(f"/api/documents/{doc.id}/")
            assert response.status_code == 403
            body = response.json()
            assert set(body) == {"error"}
            text = json.dumps(body)
            for leaked in (
                "Contract",
                "signed",
                "sender@example.com",
                "signer@example.com",
                "private-source",
                "download_token",
                "created_at",
                "signing_deadline",
                "sessions",
            ):
                assert leaked not in text


@pytest.mark.django_db
def test_owner_and_draft_holder_keep_full_payload(tmp_path):
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        owner_client, owner = _account("owner@example.com")
        doc, _ = _document(owner)

        own = owner_client.get(f"/api/documents/{doc.id}/").json()
        assert own["sender_email"] == "sender@example.com"
        assert own["signer_list"] == [
            {"name": "Signer", "email": "signer@example.com"}
        ]
        assert own["source_url"] == "https://example.com/private-source"
        assert own["sessions"][0]["signer_email"] == "signer@example.com"
        assert own["signed_file"] is not None

        draft = (
            APIClient()
            .get(f"/api/documents/{doc.id}/", HTTP_X_DRAFT_TOKEN=doc.draft_token)
            .json()
        )
        assert draft["sender_email"] == "sender@example.com"
        assert draft["sessions"][0]["signer_email"] == "signer@example.com"
        assert draft["signed_file"] is not None
        # The signing URL stays owner-only even for the draft holder.
        assert "signing_url" not in draft


@pytest.mark.django_db
def test_signer_token_gets_file_links_only(tmp_path):
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        _, owner = _account("owner@example.com")
        doc, session = _document(owner)

        body = (
            APIClient()
            .get(
                f"/api/documents/{doc.id}/",
                HTTP_X_SESSION_TOKEN=str(session.token),
            )
            .json()
        )
        assert set(body) == {"id", "original_file", "signed_file"}
        assert body["signed_file"].startswith(
            f"/api/documents/{doc.id}/files/signed/?download_token="
        )
        assert body["original_file"] is not None
        assert "Contract" not in json.dumps(body)
        assert APIClient().get(body["signed_file"]).status_code == 200


@pytest.mark.django_db
def test_wrong_draft_or_session_token_gets_no_tracking_details(tmp_path):
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        _, owner = _account("owner@example.com")
        doc, _ = _document(owner)
        for headers in (
            {"HTTP_X_DRAFT_TOKEN": "wrong-token"},
            {"HTTP_X_SESSION_TOKEN": "wrong-token"},
        ):
            response = APIClient().get(f"/api/documents/{doc.id}/", **headers)
            assert response.status_code == 403
            assert set(response.json()) == {"error"}


@pytest.mark.django_db
@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"
)
def test_sealed_copy_tracking_link_goes_to_sender_only(tmp_path):
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        _, owner = _account("owner@example.com")
        doc, session = _document(owner)

        send_sealed_notifications(doc, session, "seal-hash")
        by_recipient = {m.to[0]: m for m in mail.outbox}
        assert set(by_recipient) == {
            "sender@example.com",
            "signer@example.com",
        }
        assert f"/d/{doc.id}" in by_recipient["sender@example.com"].body
        assert "/d/" not in by_recipient["signer@example.com"].body
        assert by_recipient["signer@example.com"].attachments

        mail.outbox.clear()
        send_signer_copy(doc, session, "seal-hash")
        assert [m.to for m in mail.outbox] == [["signer@example.com"]]
        assert "/d/" not in mail.outbox[0].body
