"""Signing deadlines and automatic reminders (#266).

A sender sets a signing deadline (date) at draft creation or on the
draft; at send the sessions expire at the deadline, so it is the
hard cutoff, and without one the deadline defaults to the sessions'
30-day expiry. Pending signers are reminded 7 days, 3 days, and 1
day before the deadline; a milestone whose due date is at or before
the send is skipped, never backfilled. Reminders stop when the
document is signed, declined, cancelled, or expired, never reach a
signer who already completed, and are not signature events: no audit
event, no webhook event.
"""

import json
from datetime import datetime, timedelta, timezone as dt_timezone

import pytest
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.signing.models import AuditEvent, Document, SigningReminder, SigningSession
from apps.signing.tests import (
    SIG_DATA_URL,
    SIGNER_AFFIRMATIONS,
    _session_token,
    make_pdf_bytes,
    upload_document,
    upload_draft,
    verify_sender,
)
from apps.webhooks.models import WebhookDelivery


def _date_in(days: int) -> str:
    return (timezone.now() + timedelta(days=days)).strftime("%Y-%m-%d")


def _datetime_in(**kwargs) -> str:
    return (timezone.now() + timedelta(**kwargs)).isoformat()


def _send_with_deadline(client, deadline, reminders_enabled=None):
    """Upload a draft with a deadline, then send it. Returns the
    SEND response (or the draft response when creation fails)."""
    payload = {
        "title": "Contract",
        "sender_email": "sender@example.com",
        "file": SimpleUploadedFile(
            "contract.pdf", make_pdf_bytes(), content_type="application/pdf"
        ),
        "signers": json.dumps([{"name": "", "email": "jane@example.com"}]),
        "signing_deadline": deadline,
    }
    if reminders_enabled is not None:
        payload["reminders_enabled"] = "true" if reminders_enabled else "false"
    draft = client.post("/api/documents/", payload, format="multipart")
    if draft.status_code != 201:
        return draft
    doc_id = draft.json()["id"]
    verify_sender(client, doc_id, draft.json().get("draft_token"))
    token = draft.json()["draft_token"]
    return client.post(
        f"/api/documents/{doc_id}/send/",
        {"sender_age_representation": True},
        format="json",
        HTTP_X_DRAFT_TOKEN=token,
    )


def _reminders():
    return [m for m in mail.outbox if m.subject.startswith("Reminder:")]


@pytest.mark.django_db
def test_deadline_rejects_a_past_date():
    client = APIClient()
    response = client.post(
        "/api/documents/",
        {
            "title": "Contract",
            "sender_email": "sender@example.com",
            "file": SimpleUploadedFile(
                "contract.pdf", make_pdf_bytes(), content_type="application/pdf"
            ),
            "signers": json.dumps([{"name": "", "email": "jane@example.com"}]),
            "signing_deadline": _date_in(-1),
        },
        format="multipart",
    )
    assert response.status_code == 400
    assert "future" in response.json()["error"]


@pytest.mark.django_db
def test_deadline_rejects_a_date_beyond_the_30_day_window():
    client = APIClient()
    response = client.post(
        "/api/documents/",
        {
            "title": "Contract",
            "sender_email": "sender@example.com",
            "file": SimpleUploadedFile(
                "contract.pdf", make_pdf_bytes(), content_type="application/pdf"
            ),
            "signers": json.dumps([{"name": "", "email": "jane@example.com"}]),
            "signing_deadline": _date_in(31),
        },
        format="multipart",
    )
    assert response.status_code == 400
    assert "30 days" in response.json()["error"]


@pytest.mark.django_db
def test_deadline_rejects_a_malformed_value():
    client = APIClient()
    response = client.post(
        "/api/documents/",
        {
            "title": "Contract",
            "sender_email": "sender@example.com",
            "file": SimpleUploadedFile(
                "contract.pdf", make_pdf_bytes(), content_type="application/pdf"
            ),
            "signers": json.dumps([{"name": "", "email": "jane@example.com"}]),
            "signing_deadline": "soon",
        },
        format="multipart",
    )
    assert response.status_code == 400


@pytest.mark.django_db
def test_deadline_date_is_stored_as_the_end_of_that_day():
    client = APIClient()
    response = client.post(
        "/api/documents/",
        {
            "title": "Contract",
            "sender_email": "sender@example.com",
            "file": SimpleUploadedFile(
                "contract.pdf", make_pdf_bytes(), content_type="application/pdf"
            ),
            "signers": json.dumps([{"name": "", "email": "jane@example.com"}]),
            "signing_deadline": _date_in(10),
        },
        format="multipart",
    )
    assert response.status_code == 201
    body = response.json()
    # The wire form renders in the server timezone; the stored
    # instant is the end of the chosen day, UTC.
    stored = datetime.fromisoformat(body["signing_deadline"])
    assert stored.date().isoformat() == _date_in(10)
    assert stored.astimezone(dt_timezone.utc).strftime("%H:%M:%S") == "23:59:59"
    assert body["reminders_enabled"] is True


@pytest.mark.django_db
def test_patch_draft_changes_deadline_and_reminder_switch():
    client = APIClient()
    draft = upload_draft(client).json()
    doc_id, token = draft["id"], draft["draft_token"]
    response = client.patch(
        f"/api/documents/{doc_id}/",
        {
            "signing_deadline": _date_in(5),
            "reminders_enabled": False,
        },
        format="json",
        HTTP_X_DRAFT_TOKEN=token,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["signing_deadline"].startswith(_date_in(5))
    assert body["reminders_enabled"] is False
    # A past date is rejected on PATCH too.
    response = client.patch(
        f"/api/documents/{doc_id}/",
        {"signing_deadline": _date_in(-1)},
        format="json",
        HTTP_X_DRAFT_TOKEN=token,
    )
    assert response.status_code == 400


@pytest.mark.django_db
def test_send_without_a_deadline_defaults_to_the_30_day_expiry():
    sent = upload_document(APIClient()).json()
    doc = Document.objects.get(pk=sent["document"]["id"])
    session = SigningSession.objects.get(pk=sent["sessions"][0]["id"])
    assert doc.signing_deadline is not None
    assert doc.signing_deadline == session.expires_at
    assert session.expires_at > timezone.now() + timedelta(days=29)
    assert sent["document"]["signing_deadline"] is not None


@pytest.mark.django_db
def test_send_with_a_deadline_expires_sessions_at_the_deadline():
    sent = _send_with_deadline(APIClient(), _date_in(5)).json()
    doc = Document.objects.get(pk=sent["document"]["id"])
    session = SigningSession.objects.get(pk=sent["sessions"][0]["id"])
    assert doc.signing_deadline == session.expires_at
    assert session.expires_at.date() == (
        timezone.now() + timedelta(days=5)
    ).date()
    assert sent["document"]["signing_deadline"].startswith(_date_in(5))


@pytest.mark.django_db
def test_send_with_a_passed_deadline_is_rejected():
    client = APIClient()
    draft = upload_draft(client).json()
    doc_id, token = draft["id"], draft["draft_token"]
    # The deadline was valid at creation; time passed before send.
    doc = Document.objects.get(pk=doc_id)
    doc.signing_deadline = timezone.now() - timedelta(hours=1)
    doc.save(update_fields=["signing_deadline"])
    response = client.post(
        f"/api/documents/{doc_id}/send/",
        {"sender_age_representation": True},
        format="json",
        HTTP_X_DRAFT_TOKEN=token,
    )
    assert response.status_code == 409
    assert "deadline" in response.json()["error"]


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_reminder_command_sends_the_7d_milestone_once():
    client = APIClient()
    sent = _send_with_deadline(client, _datetime_in(days=7)).json()
    session = SigningSession.objects.get(pk=sent["sessions"][0]["id"])
    # The 7-day milestone falls due after the send: backdate the
    # send moment so due_at sits inside (sent, now].
    session.created_at = timezone.now() - timedelta(days=1)
    session.save(update_fields=["created_at"])
    mail.outbox.clear()
    audit_before = AuditEvent.objects.count()
    deliveries_before = WebhookDelivery.objects.count()

    call_command("send_signing_reminders")
    assert len(_reminders()) == 1
    reminder = _reminders()[0]
    assert reminder.to == ["jane@example.com"]
    assert "/s/" in reminder.body
    assert "by " in reminder.body
    row = SigningReminder.objects.get(session=session)
    assert row.milestone == "7d"
    assert row.sent_to == "jane@example.com"
    # A reminder is not a signature event: no audit event, no
    # webhook delivery.
    assert AuditEvent.objects.count() == audit_before
    assert WebhookDelivery.objects.count() == deliveries_before

    call_command("send_signing_reminders")
    assert len(_reminders()) == 1


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_reminder_command_skips_milestones_due_before_the_send():
    # A 2-day deadline: the 7d and 3d due dates already passed when
    # the document was sent, so they are skipped, never backfilled;
    # the 1d milestone is not due yet.
    client = APIClient()
    sent = _send_with_deadline(client, _datetime_in(days=2)).json()
    assert sent["document"]["status"] == "pending"
    mail.outbox.clear()
    call_command("send_signing_reminders")
    assert _reminders() == []
    assert SigningReminder.objects.count() == 0


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_reminder_command_sends_each_due_milestone_but_not_the_early_one():
    client = APIClient()
    sent = _send_with_deadline(client, _datetime_in(days=1)).json()
    session = SigningSession.objects.get(pk=sent["sessions"][0]["id"])
    # Sent 3 days ago: the 7d due date predates the send (skipped),
    # the 3d and 1d due dates fall inside (sent, now].
    session.created_at = timezone.now() - timedelta(days=3)
    session.save(update_fields=["created_at"])
    mail.outbox.clear()
    call_command("send_signing_reminders")
    assert len(_reminders()) == 2
    assert {r.milestone for r in SigningReminder.objects.all()} == {"3d", "1d"}


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_reminder_command_ignores_a_signed_session():
    client = APIClient()
    sent = _send_with_deadline(client, _datetime_in(days=7)).json()
    session = SigningSession.objects.get(pk=sent["sessions"][0]["id"])
    token = _session_token(session.id)
    signed = client.post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, **SIGNER_AFFIRMATIONS},
        format="json",
    )
    assert signed.status_code == 200
    session.created_at = timezone.now() - timedelta(days=1)
    session.save(update_fields=["created_at"])
    mail.outbox.clear()
    call_command("send_signing_reminders")
    assert _reminders() == []


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_reminder_command_ignores_a_declined_session():
    client = APIClient()
    sent = _send_with_deadline(client, _datetime_in(days=7)).json()
    session = SigningSession.objects.get(pk=sent["sessions"][0]["id"])
    token = _session_token(session.id)
    declined = client.post(
        f"/api/sessions/{token}/decline/",
        {"reason": "not mine"},
        format="json",
    )
    assert declined.status_code == 200
    session.created_at = timezone.now() - timedelta(days=1)
    session.save(update_fields=["created_at"])
    mail.outbox.clear()
    call_command("send_signing_reminders")
    assert _reminders() == []


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_reminder_command_ignores_cancelled_and_expired_documents():
    client = APIClient()
    sent = _send_with_deadline(client, _datetime_in(days=7)).json()
    doc = Document.objects.get(pk=sent["document"]["id"])
    session = SigningSession.objects.get(pk=sent["sessions"][0]["id"])
    session.created_at = timezone.now() - timedelta(days=1)
    session.save(update_fields=["created_at"])
    mail.outbox.clear()
    doc.status = Document.Status.CANCELLED
    doc.save(update_fields=["status"])
    call_command("send_signing_reminders")
    assert _reminders() == []
    doc.status = Document.Status.EXPIRED
    doc.save(update_fields=["status"])
    call_command("send_signing_reminders")
    assert _reminders() == []


@pytest.mark.django_db
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_reminders_endpoint_history_and_switch():
    client = APIClient()
    sent = _send_with_deadline(client, _datetime_in(days=7)).json()
    doc_id = sent["document"]["id"]
    session = SigningSession.objects.get(pk=sent["sessions"][0]["id"])
    session.created_at = timezone.now() - timedelta(days=1)
    session.save(update_fields=["created_at"])
    mail.outbox.clear()
    call_command("send_signing_reminders")
    assert len(_reminders()) == 1

    # The sender reads the history with the draft token; a stranger
    # gets 403.
    draft = Document.objects.get(pk=doc_id)
    history = client.get(
        f"/api/documents/{doc_id}/reminders/",
        HTTP_X_DRAFT_TOKEN=draft.draft_token,
    )
    assert history.status_code == 200
    body = history.json()
    assert body["reminders_enabled"] is True
    assert len(body["reminders"]) == 1
    assert body["reminders"][0]["milestone"] == "7d"
    assert body["reminders"][0]["signer_email"] == "jane@example.com"
    assert client.get(f"/api/documents/{doc_id}/reminders/").status_code == 403

    # Turning reminders off stops the next milestone.
    off = client.post(
        f"/api/documents/{doc_id}/reminders/",
        {"reminders_enabled": False},
        format="json",
        HTTP_X_DRAFT_TOKEN=draft.draft_token,
    )
    assert off.status_code == 200
    assert off.json()["reminders_enabled"] is False
    session.created_at = timezone.now() - timedelta(days=5)
    session.save(update_fields=["created_at"])
    mail.outbox.clear()
    call_command("send_signing_reminders")
    assert _reminders() == []
    # And back on again.
    on = client.post(
        f"/api/documents/{doc_id}/reminders/",
        {"reminders_enabled": True},
        format="json",
        HTTP_X_DRAFT_TOKEN=draft.draft_token,
    )
    assert on.json()["reminders_enabled"] is True


@pytest.mark.django_db
def test_reminders_switch_rejected_once_the_document_is_signed():
    client = APIClient()
    sent = upload_document(client).json()
    doc_id = sent["document"]["id"]
    session = SigningSession.objects.get(pk=sent["sessions"][0]["id"])
    token = _session_token(session.id)
    assert (
        client.post(
            f"/api/sessions/{token}/sign/",
            {"signature": SIG_DATA_URL, **SIGNER_AFFIRMATIONS},
            format="json",
        ).status_code
        == 200
    )
    draft = Document.objects.get(pk=doc_id)
    response = client.post(
        f"/api/documents/{doc_id}/reminders/",
        {"reminders_enabled": False},
        format="json",
        HTTP_X_DRAFT_TOKEN=draft.draft_token,
    )
    assert response.status_code == 409


@pytest.mark.django_db
def test_create_with_reminders_off_keeps_them_off():
    sent = _send_with_deadline(
        APIClient(), _date_in(5), reminders_enabled=False
    ).json()
    doc = Document.objects.get(pk=sent["document"]["id"])
    assert doc.reminders_enabled is False
    assert sent["document"]["reminders_enabled"] is False


@pytest.mark.django_db
def test_signer_payload_and_invite_carry_the_deadline():
    client = APIClient()
    deadline = _date_in(5)
    sent = _send_with_deadline(client, deadline).json()
    session = SigningSession.objects.get(pk=sent["sessions"][0]["id"])
    payload = client.get(f"/api/sessions/{session.token}/").json()
    assert payload["signing_deadline"].startswith(deadline)
    invites = [m for m in mail.outbox if "jane@example.com" in m.to]
    assert invites and f"Please sign by {deadline}" in invites[0].body


@pytest.mark.django_db
def test_signer_payload_deadline_defaults_to_link_expiry():
    # No sender-set deadline: send stamps the 30-day link expiry as
    # the deadline, and the signer payload carries that date.
    client = APIClient()
    sent = upload_document(client).json()
    session = SigningSession.objects.get(pk=sent["sessions"][0]["id"])
    payload = client.get(f"/api/sessions/{session.token}/").json()
    assert payload["signing_deadline"] == payload["expires_at"]
