"""Webhook subscription management (#261).

Managed under the account's web login (session / DRF token), never
under an API key - the same rule as API-key management in
apps.accounts.views: a leaked API key must not be able to register
an endpoint that receives every document event, or rotate the
secret that signs them. The raw signing secret is returned only
at creation (and rotation); list and detail payloads carry the
prefix only, and the encrypted secret is never exposed.
"""

import re
from urllib.parse import urlparse

from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.core.urlguard import PublicURLError, validate_public_url

from .events import EVENT_TYPES
from .models import WebhookDelivery, WebhookEndpoint

# List pagination for deliveries: 50 per page by default, 100 max.
DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _error(message, code=status.HTTP_400_BAD_REQUEST):
    return Response({"error": message}, status=code)


def _endpoint_payload(endpoint, secret: str | None = None) -> dict:
    payload = {
        "id": str(endpoint.id),
        "url": endpoint.url,
        "events": list(endpoint.events or []),
        "secret_prefix": endpoint.secret_prefix,
        "is_active": endpoint.is_active,
        "disabled_at": endpoint.disabled_at,
        "consecutive_failures": endpoint.consecutive_failures,
        "created_at": endpoint.created_at,
        "updated_at": endpoint.updated_at,
    }
    if secret is not None:
        payload["secret"] = secret
    return payload


def _delivery_payload(delivery: WebhookDelivery) -> dict:
    return {
        "id": str(delivery.id),
        "endpoint_id": str(delivery.endpoint_id),
        "event_type": delivery.event_type,
        "event_id": str(delivery.event_id),
        "document_id": str(delivery.document_id) if delivery.document_id else None,
        "payload": delivery.payload,
        "status": delivery.status,
        "attempts": delivery.attempts,
        "next_attempt_at": delivery.next_attempt_at,
        "last_status_code": delivery.last_status_code,
        "last_error": delivery.last_error,
        "delivered_at": delivery.delivered_at,
        "created_at": delivery.created_at,
    }


def _clean_url(value) -> str | None:
    """A webhook URL, stripped, or None when it is not usable.
    http/https only; https required except for loopback hosts, and
    the host must not resolve to a non-public address (loopback
    passes only under the URL_FETCH_ALLOW_PRIVATE development
    flag). Credentials in the URL are rejected - they would store
    a secret in the subscription itself. Overlong values are
    rejected rather than truncated."""
    if not isinstance(value, str):
        return None
    url = value.strip()
    if not url or len(url) > 2048:
        return None
    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    if not hostname:
        return None
    if parsed.username or parsed.password:
        return None
    if parsed.scheme == "http" and hostname.lower() not in LOCAL_HOSTS:
        return None
    # SSRF guard (#312): a host that resolves to a non-public
    # address (private, loopback, link-local/metadata) is refused
    # at registration. A host that does not resolve yet may
    # register - delivery re-validates strictly before connecting,
    # so the endpoint simply never delivers until DNS points at a
    # public address. Loopback http passes only under the
    # URL_FETCH_ALLOW_PRIVATE development flag, via the guard.
    try:
        validate_public_url(url, allow_unresolvable=True)
    except PublicURLError:
        return None
    return url


def _clean_events(value):
    """A subscribed event list, deduplicated in order, or None when
    invalid. Omitted (None) subscribes to every event; an empty
    list is rejected - an endpoint that receives nothing is a
    misconfiguration, not a subscription."""
    if value is None:
        return list(EVENT_TYPES)
    if not isinstance(value, list):
        return None
    cleaned = []
    for event in value:
        if not isinstance(event, str):
            return None
        if event not in EVENT_TYPES:
            return None
        if event not in cleaned:
            cleaned.append(event)
    return cleaned or None


def _owned_endpoint(request, endpoint_id):
    """This account's endpoint, or None. An endpoint belonging to
    another account answers the same 404 as a missing one, so
    endpoint ids never leak across accounts."""
    try:
        return WebhookEndpoint.objects.get(pk=endpoint_id, account=request.user)
    except (WebhookEndpoint.DoesNotExist, ValueError, TypeError):
        return None


def _safe_page(value, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number >= 1 else default


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
@parser_classes([JSONParser])
def webhooks(request):
    if request.method == "GET":
        endpoints = WebhookEndpoint.objects.filter(account=request.user)
        return Response([_endpoint_payload(e) for e in endpoints])

    url = _clean_url(request.data.get("url"))
    if url is None:
        return _error(
            "url must be an https URL pointing to a public address "
            "(http is allowed only for localhost in local development)"
        )
    events = _clean_events(request.data.get("events"))
    if events is None:
        return _error(
            "events must be a non-empty list of: " + ", ".join(EVENT_TYPES)
        )
    active = WebhookEndpoint.objects.filter(
        account=request.user, is_active=True
    ).count()
    if active >= WebhookEndpoint.MAX_ACTIVE_PER_ACCOUNT:
        return _error(
            f"at most {WebhookEndpoint.MAX_ACTIVE_PER_ACCOUNT} active "
            "webhook endpoints - delete or disable one to add another",
            409,
        )
    prefix, ciphertext, raw_secret = WebhookEndpoint.generate_secret()
    endpoint = WebhookEndpoint.objects.create(
        account=request.user,
        url=url,
        events=events,
        secret_prefix=prefix,
        secret_encrypted=ciphertext,
    )
    return Response(
        _endpoint_payload(endpoint, raw_secret),
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET", "PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
@parser_classes([JSONParser])
def webhook_detail(request, endpoint_id):
    endpoint = _owned_endpoint(request, endpoint_id)
    if endpoint is None:
        return _error("webhook endpoint not found", 404)
    if request.method == "DELETE":
        endpoint.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    if request.method == "GET":
        return Response(_endpoint_payload(endpoint))

    # PATCH: only the fields present are changed. Re-enabling an
    # endpoint clears its failure count and disabled stamp, so its
    # pending deliveries become retryable again.
    update_fields = []
    if "url" in request.data:
        url = _clean_url(request.data.get("url"))
        if url is None:
            return _error(
                "url must be an https URL pointing to a public address "
            "(http is allowed only for localhost in local development)"
            )
        endpoint.url = url
        update_fields.append("url")
    if "events" in request.data:
        events = _clean_events(request.data.get("events"))
        if events is None:
            return _error(
                "events must be a non-empty list of: " + ", ".join(EVENT_TYPES)
            )
        endpoint.events = events
        update_fields.append("events")
    if "is_active" in request.data:
        is_active = request.data.get("is_active")
        if not isinstance(is_active, bool):
            return _error("is_active must be a boolean")
        endpoint.is_active = is_active
        update_fields.append("is_active")
        if is_active:
            endpoint.consecutive_failures = 0
            endpoint.disabled_at = None
            update_fields += ["consecutive_failures", "disabled_at"]
        else:
            endpoint.disabled_at = timezone.now()
            update_fields.append("disabled_at")
    if update_fields:
        endpoint.save(update_fields=update_fields)
    return Response(_endpoint_payload(endpoint))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def webhook_rotate(request, endpoint_id):
    """Rotation (#261): mint a fresh signing secret for the
    endpoint, in one call. The new raw secret is returned once,
    like at creation; deliveries signed with the old secret stop
    verifying immediately. The endpoint's URL, events, and delivery
    history are untouched."""
    endpoint = _owned_endpoint(request, endpoint_id)
    if endpoint is None:
        return _error("webhook endpoint not found", 404)
    with transaction.atomic():
        prefix, ciphertext, raw_secret = WebhookEndpoint.generate_secret()
        endpoint.secret_prefix = prefix
        endpoint.secret_encrypted = ciphertext
        endpoint.save(update_fields=["secret_prefix", "secret_encrypted"])
    return Response(_endpoint_payload(endpoint, raw_secret))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def webhook_deliveries(request, endpoint_id):
    """The endpoint's delivery log, newest first. Each row carries
    the event payload that was sent, the delivery status, the
    attempt count, and the last failure - everything the account
    needs to debug a receiver without asking for server logs."""
    endpoint = _owned_endpoint(request, endpoint_id)
    if endpoint is None:
        return _error("webhook endpoint not found", 404)
    deliveries = WebhookDelivery.objects.filter(endpoint=endpoint)
    total = deliveries.count()
    page = _safe_page(request.query_params.get("page"), 1)
    page_size = min(
        max(
            _safe_page(request.query_params.get("page_size"), DEFAULT_PAGE_SIZE),
            1,
        ),
        MAX_PAGE_SIZE,
    )
    start = (page - 1) * page_size
    page_deliveries = deliveries[start : start + page_size]
    return Response(
        {
            "deliveries": [_delivery_payload(d) for d in page_deliveries],
            "page": page,
            "page_size": page_size,
            "total": total,
        }
    )
