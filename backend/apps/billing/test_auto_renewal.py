"""Auto-renewal acknowledgment, confirmation, reminder (#432)."""

from datetime import timedelta
from unittest import mock

import pytest
from django.core import mail
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Account

from .models import PremiumRenewalRecord

PRICE_ENV = {
    "STRIPE_SECRET_KEY": "sk_test_x",
    "STRIPE_PRICE_ID_MONTHLY": "price_monthly",
    "STRIPE_PRICE_ID_ANNUAL": "price_annual",
    "STRIPE_WEBHOOK_SECRET": "whsec_x",
    "EMAIL_BACKEND": "django.core.mail.backends.locmem.EmailBackend",
}


def _authed_client(email="payer@example.com"):
    account = Account.objects.create_user(
        email=email, password="longpassword1"
    )
    token = APIClient().post(
        "/api/auth/login/",
        {"email": email, "password": "longpassword1"},
        format="json",
    ).json()["token"]
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    return client, account


class _FakeEvent:
    def __init__(self, etype, obj):
        self._d = {"type": etype, "data": {"object": obj}}

    def to_dict(self):
        return self._d


def _post_event(obj, etype="checkout.session.completed"):
    event = _FakeEvent(etype, obj)
    with mock.patch(
        "apps.billing.views.stripe.Webhook.construct_event",
        return_value=event,
    ):
        return APIClient().post(
            "/api/billing/webhook/",
            {"x": 1},
            format="json",
            HTTP_STRIPE_SIGNATURE="sig",
        )


@pytest.mark.django_db
@override_settings(**PRICE_ENV)
@pytest.mark.parametrize(
    "body",
    [{"plan": "annual"}, {"plan": "annual", "auto_renewal_acknowledged": False},
     {"plan": "annual", "auto_renewal_acknowledged": "true"}],
)
def test_checkout_without_acknowledgment_starts_no_payment(body):
    client, account = _authed_client()
    with mock.patch(
        "apps.billing.views.stripe.checkout.Session.create"
    ) as create_session:
        response = client.post("/api/billing/checkout/", body, format="json")
    assert response.status_code == 400
    assert "auto-renewal" in response.json()["error"]
    create_session.assert_not_called()
    assert not PremiumRenewalRecord.objects.filter(account=account).exists()


@pytest.mark.django_db
@override_settings(**PRICE_ENV)
def test_checkout_with_acknowledgment_records_it_before_payment():
    client, account = _authed_client()
    with mock.patch(
        "apps.billing.views.stripe.Customer.create",
        return_value=mock.Mock(id="cus_1"),
    ), mock.patch(
        "apps.billing.views.stripe.checkout.Session.create",
        return_value=mock.Mock(url="https://checkout.stripe/x"),
    ) as create_session:
        response = client.post(
            "/api/billing/checkout/",
            {"plan": "annual", "auto_renewal_acknowledged": True},
            format="json",
        )
    assert response.status_code == 200
    record = PremiumRenewalRecord.objects.get(account=account)
    assert record.plan == "annual"
    assert record.acknowledged_at is not None
    assert record.confirmation_sent_at is None
    kwargs = create_session.call_args.kwargs
    assert kwargs["metadata"]["plan"] == "annual"
    assert kwargs["subscription_data"]["metadata"]["plan"] == "annual"


@pytest.mark.django_db
@override_settings(**PRICE_ENV)
def test_webhook_sends_confirmation_with_terms_once():
    account = Account.objects.create_user(
        email="confirm@example.com", password="longpassword1"
    )
    PremiumRenewalRecord.objects.create(
        account=account, plan="annual", acknowledged_at=timezone.now()
    )
    period_end = timezone.now() + timedelta(days=365)
    obj = {
        "customer": "cus_9",
        "subscription": "sub_9",
        "metadata": {"account_id": str(account.id), "plan": "annual"},
    }
    with mock.patch(
        "apps.billing.views.stripe.Subscription.retrieve",
        return_value={
            "current_period_end": int(period_end.timestamp())
        },
    ):
        assert _post_event(obj).status_code == 200
        # A retried webhook must not resend the confirmation.
        assert _post_event(obj).status_code == 200

    assert len(mail.outbox) == 1
    message = mail.outbox[0]
    assert message.to == ["confirm@example.com"]
    body = message.body
    assert "$50/year" in body
    assert "renews automatically every year at $50" in body
    assert "cancel online" in body
    assert "Manage billing" in body
    assert "non-refundable" in body
    assert period_end.date().isoformat() in body

    record = PremiumRenewalRecord.objects.get(account=account)
    assert record.confirmation_sent_at is not None
    assert record.stripe_subscription_id == "sub_9"
    assert record.current_period_end is not None
    account.refresh_from_db()
    assert account.tier == Account.Tier.PREMIUM


@pytest.mark.django_db
@override_settings(**PRICE_ENV)
def test_online_cancellation_through_billing_portal():
    client, account = _authed_client()
    account.stripe_customer_id = "cus_1"
    account.save(update_fields=["stripe_customer_id"])
    with mock.patch(
        "apps.billing.views.stripe.billing_portal.Session.create",
        return_value=mock.Mock(url="https://billing.stripe/portal"),
    ) as create_portal:
        response = client.post("/api/billing/portal/")
    assert response.status_code == 200
    assert response.json()["url"] == "https://billing.stripe/portal"
    assert create_portal.call_args.kwargs["customer"] == "cus_1"


def _annual_record(email, days_until_renewal, **kwargs):
    account = Account.objects.create_user(
        email=email, password="longpassword1"
    )
    account.tier = Account.Tier.PREMIUM
    account.stripe_subscription_id = f"sub_{email}"
    account.save(update_fields=["tier", "stripe_subscription_id"])
    defaults = {
        "plan": "annual",
        "acknowledged_at": timezone.now() - timedelta(days=320),
        "confirmation_sent_at": timezone.now() - timedelta(days=320),
        "stripe_subscription_id": account.stripe_subscription_id,
        "current_period_end": timezone.now()
        + timedelta(days=days_until_renewal),
    }
    defaults.update(kwargs)
    return PremiumRenewalRecord.objects.create(account=account, **defaults)


@pytest.mark.django_db
@override_settings(**PRICE_ENV)
def test_annual_reminder_window_and_dedupe():
    due = _annual_record("due@example.com", 45)
    _annual_record("soon@example.com", 20)
    _annual_record("later@example.com", 70)
    _annual_record("monthly@example.com", 45, plan="monthly")
    _annual_record(
        "cancelled@example.com", 45, cancel_at_period_end=True
    )
    _annual_record(
        "unconfirmed@example.com", 45, confirmation_sent_at=None
    )

    call_command("send_annual_renewal_reminders")
    assert len(mail.outbox) == 1
    message = mail.outbox[0]
    assert message.to == ["due@example.com"]
    assert "renews automatically on" in message.body
    assert "$50" in message.body
    assert "cancel online" in message.body
    assert "non-refundable" in message.body
    due.refresh_from_db()
    assert due.reminder_sent_for_period_end == due.current_period_end

    # Daily cron inside the window sends exactly once per renewal.
    call_command("send_annual_renewal_reminders")
    assert len(mail.outbox) == 1


@pytest.mark.django_db
@override_settings(**PRICE_ENV)
def test_annual_reminder_backfills_period_end_from_stripe():
    record = _annual_record(
        "backfill@example.com", 45, current_period_end=None
    )
    period_end = timezone.now() + timedelta(days=40)
    with mock.patch(
        "apps.billing.management.commands."
        "send_annual_renewal_reminders.stripe.Subscription.retrieve",
        return_value={
            "current_period_end": int(period_end.timestamp())
        },
    ):
        call_command("send_annual_renewal_reminders")
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["backfill@example.com"]
    record.refresh_from_db()
    assert record.current_period_end is not None
    assert record.reminder_sent_for_period_end == record.current_period_end
