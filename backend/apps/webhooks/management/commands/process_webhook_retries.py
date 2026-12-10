"""Retry due webhook deliveries (#261).

Deliveries that failed their first attempt are scheduled with
backoff (delivery.py: 1m, 5m, 15m, 1h, 6h). This command attempts
every pending delivery whose next attempt is due and whose
endpoint is still active. Run it on a schedule, e.g. every minute:

    * * * * * cd /app && python manage.py process_webhook_retries

A delivery that exhausts its retries is left failed; an endpoint
that keeps failing is auto-disabled by the delivery itself, so
this command never hammers a dead receiver. Re-enabling the
endpoint makes its pending deliveries retryable again.
"""

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.webhooks.delivery import attempt_delivery
from apps.webhooks.models import WebhookDelivery


class Command(BaseCommand):
    help = "Attempt webhook deliveries whose retry is due."

    def handle(self, *args, **options):
        now = timezone.now()
        due = (
            WebhookDelivery.objects.filter(
                status=WebhookDelivery.Status.PENDING,
                next_attempt_at__lte=now,
                endpoint__is_active=True,
            )
            .select_related("endpoint")
            .order_by("next_attempt_at")
        )
        attempted = 0
        delivered = 0
        for delivery in due:
            attempted += 1
            if attempt_delivery(delivery):
                delivered += 1
        self.stdout.write(
            f"attempted {attempted} webhook deliverie(s), "
            f"{delivered} delivered"
        )
