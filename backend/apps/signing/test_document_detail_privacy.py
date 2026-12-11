"""Document detail privacy tests (#318): the anonymous tracking
payload carries no email addresses, file URLs, signer list, or
source URL; the owner and draft-token holder keep the full payload;
a signer session token gets the trimmed payload plus file links."""

import json

import pytest
from django.core.files.base import ContentFile
from django.test import override_settings
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.accounts.models import Account

from .models import Document, SigningSession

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
def test_anonymous_and_other_account_payloads_are_trimmed(tmp_path):
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        _, owner = _account("owner@example.com")
        other_client, _ = _account("other@example.com")
        doc, _ = _document(owner)

        for client in (APIClient(), other_client):
            response = client.get(f"/api/documents/{doc.id}/")
            assert response.status_code == 200
            body = response.json()
            assert PRIVATE_KEYS.isdisjoint(body)
            assert body["title"] == "Contract"
            assert body["status"] == "signed"
            assert body["sessions"] == [
                {"order": 0, "status": "signed", "signed_at": None}
            ]
            text = json.dumps(body)
            assert "sender@example.com" not in text
            assert "signer@example.com" not in text
            assert "private-source" not in text
            assert "download_token" not in text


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
def test_signer_token_gets_trimmed_payload_with_file_links(tmp_path):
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
        assert body["signed_file"].startswith(
            f"/api/documents/{doc.id}/files/signed/?download_token="
        )
        assert body["original_file"] is not None
        for key in PRIVATE_KEYS - {"original_file", "signed_file"}:
            assert key not in body
        assert "signer@example.com" not in json.dumps(body)
        assert APIClient().get(body["signed_file"]).status_code == 200


@pytest.mark.django_db
def test_wrong_draft_or_session_token_stays_trimmed(tmp_path):
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        _, owner = _account("owner@example.com")
        doc, _ = _document(owner)
        for headers in (
            {"HTTP_X_DRAFT_TOKEN": "wrong-token"},
            {"HTTP_X_SESSION_TOKEN": "wrong-token"},
        ):
            body = APIClient().get(f"/api/documents/{doc.id}/", **headers).json()
            assert PRIVATE_KEYS.isdisjoint(body)
