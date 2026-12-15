"""Auto-renewal acknowledgment and reminder records (#432).

One row per premium checkout attempt that presented the
auto-renewal acknowledgment. The row is created when checkout
starts (the acknowledgment), completed by the Stripe webhook when
payment succeeds (confirmation email, subscription, renewal date),
and read by the annual reminder command. Rows for abandoned
checkouts stay unconfirmed and are ignored by the reminder flow.
"""

import uuid

from django.db import models


class PremiumRenewalRecord(models.Model):
    class Plan(models.TextChoices):
        MONTHLY = "monthly", "Monthly"
        ANNUAL = "annual", "Annual"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey(
        "accounts.Account",
        related_name="premium_renewal_records",
        on_delete=models.CASCADE,
    )
    plan = models.CharField(max_length=16, choices=Plan.choices)
    # When the account holder checked the auto-renewal
    # acknowledgment, before payment.
    acknowledged_at = models.DateTimeField()
    stripe_subscription_id = models.CharField(
        max_length=255, blank=True, default=""
    )
    # Next renewal (end of the current paid period), as reported by
    # Stripe. Null until the webhook learns it; the reminder
    # command can backfill it from Stripe.
    current_period_end = models.DateTimeField(null=True, blank=True)
    # When the confirmation email stating the renewal terms was
    # sent. Null until payment completes - and the dedupe key that
    # keeps a retried webhook from sending it twice.
    confirmation_sent_at = models.DateTimeField(null=True, blank=True)
    # The renewal date the annual reminder was sent for, so a daily
    # cron run inside the reminder window sends exactly once per
    # renewal.
    # The subscriber already cancelled online and premium runs to
    # the period end: no renewal will happen, so no reminder.
    cancel_at_period_end = models.BooleanField(default=False)
    reminder_sent_for_period_end = models.DateTimeField(
        null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Premium {self.plan} renewal record for {self.account_id}"
