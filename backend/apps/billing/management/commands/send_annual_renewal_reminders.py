"""Annual renewal reminders (#432) - run daily from cron.

Sends one reminder per annual renewal, 30 to 60 days before the
renewal date, to premium accounts in good standing that have not
already cancelled online. The reminder states the renewal date,
price, cancellation method, and refund terms.

The renewal date comes from the PremiumRenewalRecord the webhook
maintains. Records without one (webhook retrieve failed, or the
subscription predates renewal tracking) are backfilled from Stripe
when billing is configured. Safe to run repeatedly: a reminder is
stamped with the renewal date it was sent for and never resent
for that date.
"""

import logging
from datetime import timedelta

import stripe
from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.models import Account
from apps.billing.models import PremiumRenewalRecord
from apps.billing.renewal import (
    period_end_from_subscription,
    send_annual_reminder_email,
)

log = logging.getLogger(__name__)

REMINDER_WINDOW_MIN_DAYS = 30
REMINDER_WINDOW_MAX_DAYS = 60


def _backfill_period_end(record: PremiumRenewalRecord) -> None:
    """Fill a missing renewal date from Stripe, best effort."""
    if record.current_period_end is not None:
        return
    subscription_id = (
        record.stripe_subscription_id
        or record.account.stripe_subscription_id
    )
    if not subscription_id or not settings.STRIPE_SECRET_KEY:
        return
    try:
        stripe.api_key = settings.STRIPE_SECRET_KEY
        subscription = stripe.Subscription.retrieve(subscription_id)
    except Exception:
        log.exception(
            "could not retrieve subscription %s for renewal reminder",
            subscription_id,
        )
        return
    if hasattr(subscription, "to_dict"):
        subscription = subscription.to_dict()
    period_end = period_end_from_subscription(subscription or {})
    if period_end is not None:
        record.current_period_end = period_end
        record.save(update_fields=["current_period_end", "updated_at"])


class Command(BaseCommand):
    help = (
        "Send annual Premium renewal reminders 30 to 60 days "
        "before renewal (run daily from cron)."
    )

    def handle(self, *args, **options):
        now = timezone.now()
        window_start = now + timedelta(days=REMINDER_WINDOW_MIN_DAYS)
        window_end = now + timedelta(days=REMINDER_WINDOW_MAX_DAYS)

        # Latest confirmed annual record per account: older rows are
        # abandoned checkouts or replaced subscriptions.
        records = (
            PremiumRenewalRecord.objects.filter(
                plan=PremiumRenewalRecord.Plan.ANNUAL,
                confirmation_sent_at__isnull=False,
                cancel_at_period_end=False,
                account__tier=Account.Tier.PREMIUM,
                account__billing_status=Account.BillingStatus.ACTIVE,
            )
            .select_related("account")
            .order_by("account_id", "-created_at")
        )
        latest_by_account = {}
        for record in records:
            latest_by_account.setdefault(record.account_id, record)

        sent = 0
        skipped = 0
        for record in latest_by_account.values():
            _backfill_period_end(record)
            period_end = record.current_period_end
            if period_end is None or not (
                window_start <= period_end <= window_end
            ):
                skipped += 1
                continue
            if record.reminder_sent_for_period_end == period_end:
                skipped += 1
                continue
            if send_annual_reminder_email(record):
                record.reminder_sent_for_period_end = period_end
                record.save(
                    update_fields=[
                        "reminder_sent_for_period_end",
                        "updated_at",
                    ]
                )
                sent += 1
            else:
                skipped += 1

        self.stdout.write(f"reminders_sent={sent} skipped={skipped}")
