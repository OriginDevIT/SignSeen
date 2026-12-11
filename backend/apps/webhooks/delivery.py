"""Webhook delivery: signed POST, retries with backoff, logging,
and auto-disable (#261).

The first attempt runs off-request at emission (events.py), so a
healthy receiver learns about an event immediately without the
emitting request waiting on it. A failure is
recorded on the delivery row and scheduled for retry after
RETRY_DELAYS[attempt - 1]: 1 minute, 5 minutes, 15 minutes, 1
hour, 6 hours. After MAX_ATTEMPTS failed attempts the delivery is
final (status failed, no further retry). Retries are picked up by
the ``process_webhook_retries`` management command, which a
deployment runs on a schedule (e.g. every minute); it only touches
deliveries whose next attempt is due and whose endpoint is still
active.

Every attempt re-validates the receiver URL against the shared
SSRF guard (apps.core.urlguard) before connecting, and redirects
are refused rather than followed - a public receiver must not be
able to bounce a delivery to an internal address. Failure detail
recorded on the row is a generic category only; raw transport
errors go to the server log, never to the deliveries API.

An endpoint whose deliveries keep failing is disabled after
MAX_CONSECUTIVE_FAILURES failed attempts in a row: the endpoint
stops receiving new events, and its pending deliveries wait until
the account re-enables it. Any successful delivery resets the
counter to 0. A delivery is successful iff the receiver answers
with a 2xx status; anything else - an error status, a timeout, a
connection failure - is a failure.
"""

import json
import logging
import socket
import ssl
import urllib.error
import urllib.request
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.core.urlguard import PublicURLError, validate_public_url

from .models import WebhookDelivery
from .signing import EVENT_HEADER, SIGNATURE_HEADER, signature_headers

log = logging.getLogger(__name__)

# Seconds between attempts: attempt 1 fails -> retry after 60s,
# attempt 2 -> 5m, attempt 3 -> 15m, attempt 4 -> 1h, attempt 5 ->
# 6h. Attempt 6 is the last: a failure there ends the delivery.
RETRY_DELAYS = [60, 300, 900, 3600, 21600]
MAX_ATTEMPTS = 6


def _setting(name, default):
    return getattr(settings, name, default)


def _retry_delay(attempts: int) -> int | None:
    """Seconds until the next attempt after this many failed
    attempts, or None when the delivery has run out of retries."""
    if attempts - 1 < len(RETRY_DELAYS):
        return RETRY_DELAYS[attempts - 1]
    return None


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse redirects: returning None makes urllib raise the 3xx
    as an HTTPError instead of following it to a new address the
    SSRF guard never checked."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open(request, timeout):
    """POST one delivery without following redirects. A module
    seam so tests substitute a fake receiver here instead of
    patching urllib globally."""
    opener = urllib.request.build_opener(_NoRedirectHandler)
    return opener.open(request, timeout=timeout)


def _failure_category(exc: Exception) -> str:
    """A generic, API-safe description of a transport failure.
    Raw exception text can carry internal addresses and resolver
    detail, so it is logged server-side and never stored."""
    if isinstance(exc, PublicURLError):
        if exc.reason == "unresolvable":
            return "receiver host could not be resolved"
        return "receiver URL does not point to a public address"
    if isinstance(exc, urllib.error.HTTPError):
        if 300 <= exc.code < 400:
            return (
                f"receiver answered HTTP {exc.code} redirect - "
                "redirects are not followed"
            )
        return f"receiver answered HTTP {exc.code}"
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return "delivery timed out"
    if isinstance(reason, ssl.SSLError):
        return "TLS connection to the receiver failed"
    if isinstance(reason, socket.gaierror):
        return "receiver host could not be resolved"
    if isinstance(exc, urllib.error.URLError):
        return "connection to the receiver failed"
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "delivery timed out"
    return "delivery failed"


def attempt_delivery(delivery: WebhookDelivery) -> bool:
    """One delivery attempt. Returns True on a 2xx response. Never
    raises: transport and HTTP errors are recorded on the row. A
    delivery for a disabled endpoint is left untouched - it waits
    until the endpoint is re-enabled."""
    endpoint = delivery.endpoint
    endpoint.refresh_from_db(fields=["is_active", "consecutive_failures"])
    if not endpoint.is_active:
        return False
    body = json.dumps(delivery.payload, separators=(",", ":")).encode()
    try:
        secret = endpoint.reveal_secret()
    except ValueError:
        _record_failure(
            delivery,
            None,
            "webhook secret cannot be decrypted - rotate the endpoint secret",
        )
        return False
    headers, _ = signature_headers(secret, body)
    headers[EVENT_HEADER] = delivery.event_type
    headers["Content-Type"] = "application/json"
    headers["User-Agent"] = "SignSeen-Webhooks/1.0"
    delivery.attempts += 1
    try:
        # Re-validate at delivery time (#312): DNS may have moved
        # since registration, and an endpoint registered before
        # its DNS existed must not deliver to a private address
        # once it resolves. Strict here - unresolvable fails.
        validate_public_url(endpoint.url)
        request = urllib.request.Request(
            endpoint.url, data=body, headers=headers, method="POST"
        )
        timeout = _setting("WEBHOOK_DELIVERY_TIMEOUT", 5)
        with _open(request, timeout=timeout) as response:
            status = response.status
        if 200 <= status < 300:
            _record_success(delivery, status)
            return True
        _record_failure(delivery, status, f"receiver answered HTTP {status}")
        return False
    except urllib.error.HTTPError as exc:
        _record_failure(delivery, exc.code, _failure_category(exc))
        return False
    except Exception as exc:
        log.warning(
            "webhook delivery %s to endpoint %s failed: %r",
            delivery.pk,
            endpoint.pk,
            exc,
        )
        _record_failure(delivery, None, _failure_category(exc))
        return False


def _record_success(delivery: WebhookDelivery, status: int) -> None:
    now = timezone.now()
    delivery.status = WebhookDelivery.Status.DELIVERED
    delivery.last_status_code = status
    delivery.last_error = ""
    delivery.delivered_at = now
    delivery.next_attempt_at = None
    delivery.save(
        update_fields=[
            "status",
            "attempts",
            "last_status_code",
            "last_error",
            "delivered_at",
            "next_attempt_at",
            "updated_at",
        ]
    )
    endpoint = delivery.endpoint
    if endpoint.consecutive_failures:
        endpoint.consecutive_failures = 0
        endpoint.save(update_fields=["consecutive_failures"])


def _record_failure(
    delivery: WebhookDelivery, status: int | None, error: str
) -> None:
    now = timezone.now()
    delay = _retry_delay(delivery.attempts)
    max_attempts = _setting("WEBHOOK_MAX_ATTEMPTS", MAX_ATTEMPTS)
    delivery.last_status_code = status
    delivery.last_error = error
    if delay is None or delivery.attempts >= max_attempts:
        delivery.status = WebhookDelivery.Status.FAILED
        delivery.next_attempt_at = None
    else:
        delivery.status = WebhookDelivery.Status.PENDING
        delivery.next_attempt_at = now + timedelta(seconds=delay)
    delivery.save(
        update_fields=[
            "status",
            "attempts",
            "last_status_code",
            "last_error",
            "next_attempt_at",
            "updated_at",
        ]
    )
    endpoint = delivery.endpoint
    endpoint.refresh_from_db(fields=["consecutive_failures", "is_active"])
    endpoint.consecutive_failures += 1
    update_fields = ["consecutive_failures"]
    limit = _setting(
        "WEBHOOK_MAX_CONSECUTIVE_FAILURES", 5
    )
    if (
        endpoint.consecutive_failures >= limit
        and endpoint.is_active
    ):
        endpoint.is_active = False
        endpoint.disabled_at = now
        update_fields += ["is_active", "disabled_at"]
        log.warning(
            "webhook endpoint %s disabled after %d consecutive failures",
            endpoint.pk,
            endpoint.consecutive_failures,
        )
    endpoint.save(update_fields=update_fields)
