"""Core signing ceremony models.

A Document is uploaded by a sender. A SigningSession is the per-signer,
token-addressed ceremony (the QR code / link target). AuditEvents form a
hash-chained, tamper-evident trail of everything that happened.
"""

import secrets
import uuid
from datetime import timedelta

from django.db import models
from django.utils import timezone


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def default_session_expiry():
    return timezone.now() + timedelta(days=30)


class Document(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PENDING = "pending", "Pending"
        SIGNED = "signed", "Signed"
        EXPIRED = "expired", "Expired"
        # Voided by the sender through the public API (#260): a draft
        # or a pending document only. Its sessions are expired with
        # it, so no signing link survives; signed sessions stay signed
        # as history. Cancelled documents never count toward the
        # pending or draft limits (those filter on their own status).
        CANCELLED = "cancelled", "Cancelled"

    class Source(models.TextChoices):
        UPLOAD = "upload", "Upload"
        URL = "url", "URL"

    class SigningMode(models.TextChoices):
        # Complex documents (#13): the sender chooses whether signers
        # sign strictly in order or all at once. Sequential is the
        # #8 multi-signer default; parallel lifts the order gating.
        SEQUENTIAL = "sequential", "Sequential"
        PARALLEL = "parallel", "Parallel"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=255)
    original_file = models.FileField(upload_to="originals/")
    original_filename = models.CharField(max_length=255, default="", blank=True)
    source = models.CharField(
        max_length=16, choices=Source.choices, default=Source.UPLOAD
    )
    source_url = models.URLField(blank=True, default="")
    signed_file = models.FileField(upload_to="signed/", null=True, blank=True)
    sender_email = models.EmailField()
    # Owning account for storage-tier senders; null = free one-off send
    # (identity is the sender email). Set when created while logged in.
    owner = models.ForeignKey(
        "accounts.Account",
        related_name="documents",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    signing_mode = models.CharField(
        max_length=16,
        choices=SigningMode.choices,
        default=SigningMode.SEQUENTIAL,
    )
    # Sender option (#73): every signer must attach a witness photo.
    # Set at send time, premium senders only; default off, and
    # documents sent before this shipped keep the optional behaviour.
    photo_required = models.BooleanField(default=False)
    # Signing deadline (#266): the date by which signers must sign.
    # A date the sender sets at creation (stored as the end of that
    # day, UTC); null until send, when it defaults to the sessions'
    # expiry (30 days out) - the product's existing expiry window.
    # At send the sessions expire at the deadline, so the deadline
    # is the hard cutoff, not just a nudge date.
    signing_deadline = models.DateTimeField(null=True, blank=True)
    # Automatic reminders (#266): on by default; the sender can turn
    # them off per document, before or after sending.
    reminders_enabled = models.BooleanField(default=True)
    # Draft flow (#89): step 1 creates the document as a draft - no
    # sessions, no emails - and the sender refines it (signers, fields)
    # before review + send. The draft token is the anonymous sender's
    # credential: possession authorizes draft edits (fields, PATCH,
    # send, discard) without an account. It is returned once, at
    # creation, and never appears in list payloads.
    draft_token = models.CharField(
        max_length=64, unique=True, default=generate_token
    )
    # The step-1 signer list, in signing order: [{"name": str,
    # "email": str}]. Sessions are created from it at send time, so
    # the draft carries the signers before any session exists.
    signer_list = models.JSONField(default=list, blank=True)
    # Sender identity proof (#370): an anonymous (or otherwise
    # unverified) sender must confirm control of sender_email with a
    # code emailed to that address before signing links go out, so
    # the originator named to signers and on the certificate is
    # proven, not merely typed. Verified-at is set on confirmation
    # (or left null when a verified account sends as itself - the
    # account verification is the proof). The code itself is never
    # stored, only its hash, bound to this document and address.
    sender_email_verified_at = models.DateTimeField(null=True, blank=True)
    sender_verification_code_hash = models.CharField(
        max_length=64, blank=True, default=""
    )
    sender_verification_expires_at = models.DateTimeField(
        null=True, blank=True
    )
    sender_verification_attempts = models.PositiveIntegerField(default=0)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.DRAFT
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"{self.title} ({self.status})"


class SigningSession(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SIGNED = "signed", "Signed"
        EXPIRED = "expired", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(
        Document, related_name="sessions", on_delete=models.CASCADE
    )
    token = models.CharField(max_length=64, unique=True, default=generate_token)
    signer_name = models.CharField(max_length=255, blank=True, default="")
    signer_email = models.EmailField(blank=True, default="")
    # Position in the document's signing order (multi-signer, premium).
    # Sessions sign strictly sequentially: order N becomes usable only
    # once every lower-order session for the document has signed.
    order = models.PositiveIntegerField(default=0)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING
    )
    expires_at = models.DateTimeField(default=default_session_expiry)
    # Signing alerts: first time the signer opened the link, and when
    # the expiring-soon (24h) alert was sent. Null = not yet.
    viewed_at = models.DateTimeField(null=True, blank=True)
    expiry_alert_sent_at = models.DateTimeField(null=True, blank=True)
    # When the signer submitted their signature (the
    # signature.submitted audit event's timestamp). Null until signed;
    # sessions signed before this field existed stay null.
    signed_at = models.DateTimeField(null=True, blank=True)
    # v1 device evidence: normalized snapshot of the signer's device at
    # submit time (user agent, platform, screen, tz offset). The raw
    # client payload stays in the audit trail; this is the queryable copy.
    device_evidence = models.JSONField(default=dict, blank=True)
    # Reserved for future passkey-bound sessions (WebAuthn). Unused in v1.
    webauthn_credential_id = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "created_at"]

    def predecessors_signed(self) -> bool:
        """True iff every lower-order session for this document signed.

        Parallel signing mode (#13) has no order gating: every pending
        session is active from creation."""
        if self.document.signing_mode == Document.SigningMode.PARALLEL:
            return True
        return not (
            SigningSession.objects.filter(
                document_id=self.document_id, order__lt=self.order
            )
            .exclude(status=self.Status.SIGNED)
            .exists()
        )

    def is_waiting(self) -> bool:
        """Pending, but an earlier signer in the sequence hasn't signed."""
        return self.status == self.Status.PENDING and not self.predecessors_signed()

    def is_usable(self) -> bool:
        """A session can accept a signature iff pending, unexpired, and
        activated (all earlier signers in the sequence have signed)."""
        return (
            self.status == self.Status.PENDING
            and timezone.now() < self.expires_at
            and self.predecessors_signed()
        )

    def __str__(self) -> str:
        return f"session {self.id} for {self.document_id} ({self.status})"


class SigningReminder(models.Model):
    """One automatic reminder email sent to a signer (#266).

    The sender's history: each row is one milestone email for one
    session, so re-runs never resend a milestone and the sender can
    see exactly who was reminded, when, and for which milestone. A
    reminder is not a signature event: it writes no audit event and
    emits no webhook event - the audit chain covers the ceremony
    itself, and this table is the reminder record.

    Milestones are days before the document's signing deadline:
    "7d", "3d", "1d". A milestone whose due date already passed when
    the document was sent (a deadline less than 7 days out, say) is
    skipped, never backfilled.
    """

    class Milestone(models.TextChoices):
        SEVEN_DAYS = "7d", "7 days before"
        THREE_DAYS = "3d", "3 days before"
        ONE_DAY = "1d", "1 day before"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(
        SigningSession, related_name="reminders", on_delete=models.CASCADE
    )
    milestone = models.CharField(max_length=8, choices=Milestone.choices)
    # Address the email went to, snapshotted at send time: the
    # session's signer_email can change later (completion step), and
    # the history must show where the reminder actually went.
    sent_to = models.EmailField()
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sent_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["session", "milestone"],
                name="unique_reminder_per_session_milestone",
            )
        ]

    def __str__(self) -> str:
        return f"{self.milestone} reminder to {self.sent_to} @ {self.sent_at.isoformat()}"


class DocumentField(models.Model):
    """A sender-placed field on a document (complex documents, #13).

    Placed on the converted/uploaded PDF at normalized coordinates
    (x/y are fractions of the page size, 0-1), assigned to one signer
    slot (session). A field drawn as a box also stores its normalized
    width/height; fields without a stored size render at the fixed
    per-type sizes in pdf.py (FIELD_SIZES). The sender controls
    position, type, assignment and required-ness.

    Completion happens inside the signer's submit: text/date values
    land in `value_text` (checkboxes as "true"/"false"), signature /
    initials images are stored as files like ceremony evidence and
    `value_file` carries the path. A signed-date field is the
    exception: the signer cannot edit it, so the server fills
    `value_text` with the submit date (YYYY-MM-DD) at submit time.
    A field counts as completed iff `completed_at` is set.
    """

    class Type(models.TextChoices):
        SIGNATURE = "signature", "Signature"
        INITIALS = "initials", "Initials"
        CHECKBOX = "checkbox", "Checkbox"
        TEXT = "text", "Text"
        DATE = "date", "Date"
        SIGNED_DATE = "signed_date", "Signed date"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(
        Document, related_name="fields", on_delete=models.CASCADE
    )
    # The session this field belongs to once the document is sent.
    # Null while the document is a draft: fields are assigned to a
    # signer slot (signer_index) first, and linked to the session
    # created for that slot at send time.
    session = models.ForeignKey(
        SigningSession,
        related_name="fields",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    # Position in the draft's signer list (0-based). The assignment
    # the sender chose at placement time; send links the field to the
    # session created for this slot.
    signer_index = models.PositiveIntegerField(default=0)
    field_type = models.CharField(max_length=16, choices=Type.choices)
    page = models.PositiveIntegerField()  # 1-based
    x = models.FloatField()
    y = models.FloatField()
    # Normalized width/height of a drawn box (fractions of the page
    # size, 0-1). Null for fields placed by a click or before drawn
    # boxes existed - those render at the fixed per-type sizes.
    width = models.FloatField(null=True, blank=True)
    height = models.FloatField(null=True, blank=True)
    required = models.BooleanField(default=True)
    value_text = models.TextField(blank=True, default="")
    value_file = models.FileField(upload_to="fields/", null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["page", "created_at"]

    @property
    def is_completed(self) -> bool:
        return self.completed_at is not None

    def __str__(self) -> str:
        return f"{self.field_type} field p{self.page} for session {self.session_id}"


class AuditEvent(models.Model):
    """One link in the hash-chained audit trail.

    `hash` covers (prev_hash, timestamp, event_type, payload): any tampering
    with an earlier event breaks every later link. Images themselves are
    stored as files; the payload carries their SHA-256 digests.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(
        SigningSession, related_name="events", on_delete=models.CASCADE
    )
    event_type = models.CharField(max_length=64)
    payload = models.JSONField(default=dict)
    prev_hash = models.CharField(max_length=64)
    hash = models.CharField(max_length=64)
    # default= (not auto_now_add) so record_event can set the exact
    # timestamp that went into the hash.
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"{self.event_type} @ {self.created_at.isoformat()}"
