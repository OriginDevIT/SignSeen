"""Embedded signing (#262): the session API behind the embed.

The embed iframe loads one signer's session by its own token. The
payload for that session must carry no credential for any signer -
no token, no signing link - and no data about any other session, so
a host page embedding one signer's ceremony learns nothing about
the other signers on the document. The one exception is the
sender-as-signer session (#250): the sender's own link is exposed
to the sender, and only once it is usable.
"""
import json

import pytest
from rest_framework.test import APIClient

from apps.signing.models import SigningSession
from apps.signing.tests import upload_document


def _stored_token(session_id):
    return str(SigningSession.objects.get(pk=session_id).token)


@pytest.mark.django_db
def test_embed_session_hides_tokens_and_other_signers():
    client = APIClient()
    sent = upload_document(
        client,
        signers=[
            {"name": "Jane", "email": "jane@example.com"},
            {"name": "Sender", "email": "sender@example.com"},
        ],
    )
    assert sent.status_code == 201, sent.content
    sessions = sent.json()["sessions"]
    assert len(sessions) == 2
    jane = next(s for s in sessions if s["signer_email"] == "jane@example.com")
    sender = next(
        s for s in sessions if s["signer_email"] == "sender@example.com"
    )
    jane_token = _stored_token(jane["id"])
    sender_token = _stored_token(sender["id"])

    # The counterparty's session, as the embed loads it: no token,
    # no signing link, no list of other sessions.
    response = client.get(f"/api/sessions/{jane_token}/")
    assert response.status_code == 200
    body = response.json()
    assert body["token"] is None
    assert body["signing_url"] is None
    assert "sessions" not in body
    # Neither signer's bearer token appears anywhere in the payload.
    raw = json.dumps(body)
    assert jane_token not in raw
    assert sender_token not in raw
    assert "/s/" not in raw
    # Only this signer's own fields are present.
    assert body["signer_email"] == "jane@example.com"
    assert body["id"] == jane["id"]


@pytest.mark.django_db
def test_embed_session_shows_sender_as_signer_own_link_only():
    # The sender-as-signer session is the #250 exception: the
    # sender's own link is exposed once usable - and it is that
    # session's link only, never a counterparty's.
    client = APIClient()
    sent = upload_document(
        client,
        signers=[
            {"name": "Jane", "email": "jane@example.com"},
            {"name": "Sender", "email": "sender@example.com"},
        ],
    )
    assert sent.status_code == 201, sent.content
    sessions = sent.json()["sessions"]
    jane = next(s for s in sessions if s["signer_email"] == "jane@example.com")
    sender = next(
        s for s in sessions if s["signer_email"] == "sender@example.com"
    )
    jane_token = _stored_token(jane["id"])
    sender_token = _stored_token(sender["id"])

    response = client.get(f"/api/sessions/{sender_token}/")
    assert response.status_code == 200
    body = response.json()
    assert body["token"] == sender_token
    assert body["signing_url"].endswith(f"/s/{sender_token}")
    # Still no trace of the counterparty's credential.
    raw = json.dumps(body)
    assert jane_token not in raw
