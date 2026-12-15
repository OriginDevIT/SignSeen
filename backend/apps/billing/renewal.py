"""Auto-renewal terms, confirmation, and reminder email (#432).

The price labels match the plan labels shown at signup and on the
account page. The amount charged lives in the Stripe dashboard
price; if that price changes, update PLAN_TERMS in the same change
so the acknowledgment, confirmation, and reminder stay accurate.
Cancellation and refund wording matches the Terms of Service:
cancel online through the billing portal, premium continues to the
end of the paid period, payments are non-refundable except where
required by law.
"""

import logging
from datetime import datetime, timezone as dt_timezone

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from .models import PremiumRenewalRecord

log = logging.getLogger(__name__)

PLAN_TERMS = {
    "annual": {"price": "$50", "interval": "year", "label": "$50/year"},
    "monthly": {"price": "$5", "interval": "month", "label": "$5/month"},
}

CANCELLATION_TEXT = (
    "You can cancel online at any time from your account page: "
    "open Manage billing to reach the billing portal and cancel "
    "there. Cancelling stops future renewals, and Premium "
    "continues until the end of the current paid period."
)
REFUND_TEXT = (
    "Except where required by law, payments are non-refundable; "
    "cancelling does not refund the current paid period."
)


def record_acknowledgment(account, plan: str) -> PremiumRenewalRecord:
    """Store the pre-payment acknowledgment for a checkout attempt."""
    return PremiumRenewalRecord.objects.create(
        account=account, plan=plan, acknowledged_at=timezone.now()
    )


def latest_record(account) -> PremiumRenewalRecord | None:
    return account.premium_renewal_records.order_by("-created_at").first()


def _period_end_from_timestamp(value) -> datetime | None:
    if not isinstance(value, (int, float)) or not value:
        return None
    return datetime.fromtimestamp(value, tz=dt_timezone.utc)


def period_end_from_subscription(obj: dict) -> datetime | None:
    """current_period_end from a Stripe subscription object. Newer
    Stripe API versions carry it on the subscription item."""
    end = _period_end_from_timestamp(obj.get("current_period_end"))
    if end is not None:
        return end
    items = ((obj.get("items") or {}).get("data")) or []
    for item in items:
        end = _period_end_from_timestamp(item.get("current_period_end"))
        if end is not None:
            return end
    return None


def period_end_from_invoice(obj: dict) -> datetime | None:
    """Period end from a Stripe invoice object (renewal payment)."""
    end = _period_end_from_timestamp(obj.get("period_end"))
    if end is not None:
        return end
    lines = ((obj.get("lines") or {}).get("data")) or []
    for line in lines:
        period = line.get("period") or {}
        end = _period_end_from_timestamp(period.get("end"))
        if end is not None:
            return end
    return None


def send_confirmation_email(record: PremiumRenewalRecord) -> bool:
    """Confirmation stating price, interval, cancellation method,
    and refund terms. True when the mail backend accepted it."""
    account = record.account
    terms = PLAN_TERMS[record.plan]
    renewal_line = ""
    if record.current_period_end is not None:
        renewal_line = (
            "\nYour next renewal date is "
            f"{record.current_period_end.date().isoformat()}.\n"
        )
    sent = send_mail(
        "Your SignSeen Premium subscription and renewal terms",
        "Thank you for subscribing to SignSeen Premium.\n\n"
        f"Plan: Premium - {terms['label']}\n"
        f"Your subscription renews automatically every "
        f"{terms['interval']} at {terms['price']} until you cancel."
        f"{renewal_line}\n"
        f"{CANCELLATION_TEXT}\n\n"
        f"{REFUND_TEXT}\n\n"
        f"Account page: {settings.FRONTEND_URL}/account\n"
        "Questions: support@getsignseen.com",
        settings.DEFAULT_FROM_EMAIL,
        [account.email],
        fail_silently=True,
    )
    return bool(sent)


def send_annual_reminder_email(record: PremiumRenewalRecord) -> bool:
    """Annual renewal reminder, sent 30 to 60 days before renewal
    by the send_annual_renewal_reminders command."""
    account = record.account
    terms = PLAN_TERMS[record.plan]
    renewal_date = (
        record.current_period_end.date().isoformat()
        if record.current_period_end is not None
        else ""
    )
    sent = send_mail(
        "Your SignSeen Premium annual plan renews soon",
        "Your SignSeen Premium annual subscription renews "
        f"automatically on {renewal_date} at {terms['price']} "
        f"for another {terms['interval']}.\n\n"
        f"{CANCELLATION_TEXT}\n\n"
        f"{REFUND_TEXT}\n\n"
        f"Account page: {settings.FRONTEND_URL}/account\n"
        "Questions: support@getsignseen.com",
        settings.DEFAULT_FROM_EMAIL,
        [account.email],
        fail_silently=True,
    )
    return bool(sent)
