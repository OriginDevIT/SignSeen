"""Send signing-deadline reminders (issue #266).

Pending signers are reminded 7 days, 3 days, and 1 day before their
document's signing deadline (docs/deadlines-and-reminders.md). A
milestone whose due date already passed when the document was sent
is skipped, never backfilled. Each sent reminder is stamped in the
SigningReminder table, so re-runs never resend a milestone and the
sender can see the history through the reminders endpoint.

Reminders stop on their own: only pending sessions of pending
documents with reminders enabled are considered, only sessions that
can sign now (usable - pending, unexpired, predecessors signed in
sequential mode) are emailed, and a signer who already signed,
declined, or expired is never emailed again. A reminder is not a
signature event: no audit event is written and no webhook event is
emitted. Run on a schedule, e.g. hourly:

    0 * * * * cd /app && python manage.py send_signing_reminders
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.signing.models import Document, SigningReminder, SigningSession
from apps.signing.notifications import (
    REMINDER_MILESTONES,
    send_signing_reminder,
)


class Command(BaseCommand):
    help = "Email pending signers their deadline reminders (7d, 3d, 1d)."

    def handle(self, *args, **options):
        now = timezone.now()
        candidates = (
            SigningSession.objects.filter(
                status=SigningSession.Status.PENDING,
                document__status=Document.Status.PENDING,
                document__reminders_enabled=True,
                document__signing_deadline__isnull=False,
                document__signing_deadline__gt=now,
                expires_at__gt=now,
            )
            .select_related("document")
            .order_by("document_id", "order", "created_at")
        )

        sent = 0
        for session in candidates:
            if not session.is_usable():
                continue
            document = session.document
            for milestone, days_before in REMINDER_MILESTONES:
                due_at = document.signing_deadline - timedelta(days=days_before)
                # A milestone is due only inside (sent, now]: a due
                # date at or before the send - a deadline less than
                # 7 days out, say - is skipped, never backfilled, and
                # a future one waits for its day. The session's
                # creation is the send moment (sessions are created
                # at send).
                if not (session.created_at < due_at <= now):
                    continue
                if SigningReminder.objects.filter(
                    session=session, milestone=milestone
                ).exists():
                    continue
                signer_email = (session.signer_email or "").strip()
                if not signer_email:
                    continue
                if send_signing_reminder(document, session, milestone):
                    SigningReminder.objects.create(
                        session=session,
                        milestone=milestone,
                        sent_to=signer_email,
                    )
                    sent += 1

        self.stdout.write(f"sent {sent} signing reminder(s)")
