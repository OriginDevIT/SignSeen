"""Webhook subscriptions and delivery log (#261).

An account registers endpoints (URLs) that receive a signed JSON
payload whenever a document event happens on one of its documents.
Each endpoint's signing secret (``whsec_...``) is stored
Fernet-encrypted under a server-side key (crypto.py): the server
must be able to sign with it on every delivery, so a one-way hash
is not enough. The raw secret is shown once, at creation or
rotation, and can never be recovered from the API afterwards -
exactly like the API keys in apps.accounts.models.ApiKey. A
delivery row is written for every event an endpoint is subscribed
to, so the account can see what was sent, when, and whether the
receiver answered.

No payload here ever carries a signing link, a session token, a
draft token, or a secret: the event payload is built in events.py
from the document and its signer statuses only.
"""

import secrets
import uuid

from django.db import models

from .crypto import decrypt_secret, encrypt_secret


class WebhookEndpoint(models.Model):
    """One subscribed URL for one account (#261)."""

    # Raw secrets look like ``whsec_<43 url-safe chars>``. The prefix
    # is the first 12 characters (``whsec_`` + 6), long enough to
    # identify the secret in lists and short enough to show.
    SECRET_PREFIX_TEXT = "whsec_"
    PREFIX_LENGTH = 12
    MAX_ACTIVE_PER_ACCOUNT = 10

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey(
        "accounts.Account",
        related_name="webhook_endpoints",
        on_delete=models.CASCADE,
    )
    url = models.URLField(max_length=2048)
    # The subscribed event types, e.g. ["document.sent",
    # "document.signed"]. Validated against events.EVENT_TYPES.
    events = models.JSONField(default=list)
    # The signing secret, Fernet-encrypted (crypto.py) - the server
    # signs every delivery with it, so it must be recoverable, and
    # the ciphertext is what the database holds. The raw secret is
    # shown once, at creation or rotation.
    secret_encrypted = models.TextField()
    secret_prefix = models.CharField(max_length=12, unique=True)
    is_active = models.BooleanField(default=True)
    # When the endpoint was auto-disabled after repeated delivery
    # failures (delivery.py). Null while the endpoint is active.
    disabled_at = models.DateTimeField(null=True, blank=True)
    # Failed delivery attempts in a row, across events. Any success
    # resets it to 0; reaching the limit disables the endpoint.
    consecutive_failures = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    @classmethod
    def generate_secret(cls):
        """A fresh secret for a new (or rotated) endpoint. Returns
        (prefix, ciphertext, raw_secret): store the first two, show
        the raw secret once and never again. A prefix collision
        (vanishingly unlikely) retries with a fresh secret instead
        of failing."""
        for _ in range(5):
            raw_secret = cls.SECRET_PREFIX_TEXT + secrets.token_urlsafe(32)
            prefix = raw_secret[: cls.PREFIX_LENGTH]
            if cls.objects.filter(secret_prefix=prefix).exists():
                continue
            return prefix, encrypt_secret(raw_secret), raw_secret
        raise RuntimeError("could not generate a unique webhook secret prefix")

    def reveal_secret(self) -> str:
        """The raw signing secret, decrypted for delivery signing.
        Raises ValueError when the encryption key changed - rotate
        the endpoint's secret to recover."""
        return decrypt_secret(self.secret_encrypted)

    def __str__(self) -> str:
        return f"webhook {self.url} for {self.account_id}"


class WebhookDelivery(models.Model):
    """One attempted delivery of one event to one endpoint (#261).

    A row is created for every event an endpoint is subscribed to,
    before the first attempt, so a failed or never-attempted delivery
    is visible in the log exactly like a delivered one. Retries are
    scheduled with backoff (delivery.py); the payload is stored so
    the account can see exactly what was sent.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        DELIVERED = "delivered", "Delivered"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    endpoint = models.ForeignKey(
        WebhookEndpoint, related_name="deliveries", on_delete=models.CASCADE
    )
    event_type = models.CharField(max_length=64)
    # The event id carried in the payload: one event id per emitted
    # event, shared across every endpoint it was delivered to, so a
    # receiver can deduplicate replays of the same event.
    event_id = models.UUIDField(default=uuid.uuid4)
    document = models.ForeignKey(
        "signing.Document",
        related_name="webhook_deliveries",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    payload = models.JSONField(default=dict)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING
    )
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    last_status_code = models.PositiveIntegerField(null=True, blank=True)
    last_error = models.TextField(blank=True, default="")
    delivered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"delivery {self.event_type} to {self.endpoint_id} ({self.status})"
