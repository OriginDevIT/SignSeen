"""Expire stale signing sessions (free-tier 30-day rule, scope §3.6)
and delete abandoned drafts (#89).

Sessions already refuse signatures past expiry (410 at request time), but
without this their rows sit in PENDING forever. Run nightly, e.g.:

    0 3 * * * cd /app && python manage.py cleanup_expired

Documents older than 30 days whose sessions are all settled are flagged
EXPIRED too. Files are NOT deleted - storage enforcement is a Phase 4
concern. Drafts are the exception: a draft older than 30 days is
removed entirely, files included - a draft was never sent, so there
is nothing to keep. Expiry is operational, not ceremonial, so no audit
events are recorded (the hash chain covers the signing ceremony itself).
Expired sessions and documents DO emit a document.expired webhook
event (#261): expiry is exactly the kind of state change an
integration needs to hear about, and the webhook log - unlike the
audit chain - is the integration's record.
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.signing.models import Document, SigningSession
from apps.webhooks.events import emit_event


class Command(BaseCommand):
    help = (
        "Mark expired signing sessions (and stale pending documents) "
        "as expired; delete drafts older than 30 days."
    )

    def handle(self, *args, **options):
        now = timezone.now()

        # Sessions are expired one row at a time (not a bulk update)
        # so each one can emit its document.expired webhook event
        # with the session as the signer it is about. A session whose
        # document has no owner emits nothing (emit_event no-ops).
        expired_sessions = list(
            SigningSession.objects.filter(
                status=SigningSession.Status.PENDING, expires_at__lt=now
            ).select_related("document")
        )
        for session in expired_sessions:
            session.status = SigningSession.Status.EXPIRED
            session.save(update_fields=["status"])
            emit_event("document.expired", session.document, session)
        n_sessions = len(expired_sessions)

        cutoff = now - timedelta(days=30)
        stale_docs = list(
            Document.objects.filter(
                status=Document.Status.PENDING, created_at__lt=cutoff
            )
            .exclude(sessions__status=SigningSession.Status.PENDING)
            .distinct()
        )
        for doc in stale_docs:
            doc.status = Document.Status.EXPIRED
            doc.save(update_fields=["status"])
            emit_event("document.expired", doc)
        n_docs = len(stale_docs)

        stale_drafts = Document.objects.filter(
            status=Document.Status.DRAFT, created_at__lt=cutoff
        )
        n_drafts = 0
        for draft in stale_drafts:
            if draft.original_file:
                draft.original_file.delete(save=False)
            if draft.signed_file:
                draft.signed_file.delete(save=False)
            draft.delete()
            n_drafts += 1

        self.stdout.write(
            f"expired {n_sessions} session(s), {n_docs} document(s), "
            f"deleted {n_drafts} draft(s)"
        )
