"""Webhook event catalog, payloads, and emission (#261).

Events cover the document lifecycle: sent, viewed, signed,
completed (sealed), declined, expired. The payload carries the
event type, the document id, every signer's status, and
timestamps - and nothing a receiver could use to impersonate a
party: no signing links, no session tokens, no draft tokens, no
secrets. The sender email and signer emails identify the parties;
the document id is the key a receiver uses to match the event to
its own records.

Emission is best-effort and never breaks the ceremony that caused
it: emit_event swallows delivery errors (delivery.py records them
on the delivery row), and callers schedule it with
transaction.on_commit so a rolled-back ceremony emits nothing.
Anonymous (ownerless) documents have no account and therefore no
endpoints, so they emit nothing.
"""

import uuid

from django.db import transaction
from django.utils import timezone

from apps.signing.models import Document, SigningSession

from .delivery import attempt_delivery
from .models import WebhookDelivery, WebhookEndpoint

# The event catalog. Receivers subscribe to a subset per endpoint;
# an unknown type is never emitted and never accepted at
# registration.
EVENT_TYPES = [
    "document.sent",
    "document.viewed",
    "document.signed",
    "document.completed",
    "document.declined",
    "document.expired",
]


def _signer_payload(session: SigningSession) -> dict:
    return {
        "id": str(session.id),
        "name": session.signer_name,
        "email": session.signer_email,
        "status": session.status,
        "signed_at": (
            session.signed_at.isoformat() if session.signed_at else None
        ),
    }


def build_payload(
    event_type: str,
    document: Document,
    session: SigningSession | None = None,
    event_id: uuid.UUID | None = None,
    created_at=None,
    reason: str | None = None,
) -> dict:
    """The event payload. ``document`` is re-fetched here so the
    payload always reflects the committed state, not the caller's
    possibly stale copy. ``session`` is the signer the event is
    about (the viewer, the signer, the decliner, the expired
    session) - None for document-level events like sent."""
    document = (
        Document.objects.prefetch_related("sessions").get(pk=document.pk)
    )
    payload = {
        "id": str(event_id or uuid.uuid4()),
        "type": event_type,
        "created_at": (created_at or timezone.now()).isoformat(),
        "document_id": str(document.id),
        "document_title": document.title,
        "document_status": document.status,
        "sender_email": document.sender_email,
        "signer": _signer_payload(session) if session is not None else None,
        "signers": [
            _signer_payload(s) for s in document.sessions.all()
        ],
    }
    if reason is not None:
        payload["reason"] = reason
    return payload


def emit_event(
    event_type: str,
    document: Document,
    session: SigningSession | None = None,
    reason: str | None = None,
):
    """Deliver one event to every active endpoint of the document's
    owner that subscribes to it. A delivery row is created first
    (status pending), then attempted synchronously; a failed first
    attempt is scheduled for retry with backoff (delivery.py) and
    the failure is recorded on the row. Returns the deliveries
    created (empty when the document has no owner, no endpoints,
    or no subscriber for this event). Never raises: a webhook
    problem must never fail the ceremony that emitted the event."""
    if event_type not in EVENT_TYPES:
        raise ValueError(f"unknown webhook event type: {event_type}")
    if document.owner_id is None:
        return []
    try:
        endpoints = [
            endpoint
            for endpoint in WebhookEndpoint.objects.filter(
                account_id=document.owner_id, is_active=True
            )
            if event_type in (endpoint.events or [])
        ]
        if not endpoints:
            return []
        event_id = uuid.uuid4()
        created_at = timezone.now()
        payload = build_payload(
            event_type,
            document,
            session=session,
            event_id=event_id,
            created_at=created_at,
            reason=reason,
        )
        deliveries = []
        for endpoint in endpoints:
            delivery = WebhookDelivery.objects.create(
                endpoint=endpoint,
                event_type=event_type,
                event_id=event_id,
                document_id=document.id,
                payload=payload,
            )
            deliveries.append(delivery)
        for delivery in deliveries:
            try:
                attempt_delivery(delivery)
            except Exception:
                # Delivery bookkeeping never raises; this is a
                # belt-and-braces guard so a webhook failure can
                # never surface as a ceremony failure.
                pass
        return deliveries
    except Exception:
        return []


def emit_event_after_commit(
    event_type: str,
    document: Document,
    session: SigningSession | None = None,
    reason: str | None = None,
):
    """emit_event, deferred until the current transaction commits
    (immediately when there is none). Call sites inside a ceremony
    transaction use this so a rolled-back ceremony emits nothing."""
    transaction.on_commit(
        lambda: emit_event(event_type, document, session, reason)
    )
