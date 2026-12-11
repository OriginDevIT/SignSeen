"""HMAC signing for webhook deliveries (#261).

Every delivery carries two headers:

    X-SignSeen-Signature: t=<unix timestamp>,v1=<hex HMAC-SHA256>
    X-SignSeen-Timestamp: <unix timestamp>

The signature covers ``"<timestamp>.<raw JSON body>"`` with the
endpoint's signing secret as the HMAC key, so a receiver can verify
the payload arrived unaltered from this server, and the timestamp
lets it reject replays: a delivery older than SIGNATURE_TOLERANCE
SECONDS (5 minutes) is stale, whatever the signature says. The
timestamp is also a header of its own so a receiver that only
checks freshness does not have to parse the signature value.

Verification is constant-time (hmac.compare_digest) and fails
closed: a missing header, a malformed header, a wrong signature,
or a stale timestamp all answer False.
"""

import hashlib
import hmac
import time

SIGNATURE_HEADER = "X-SignSeen-Signature"
TIMESTAMP_HEADER = "X-SignSeen-Timestamp"
EVENT_HEADER = "X-SignSeen-Event"

# A delivery older than this is a replay, even with a valid
# signature: receivers should reject it.
SIGNATURE_TOLERANCE_SECONDS = 300


def signature_headers(secret: str, body: bytes, timestamp: int | None = None):
    """The delivery headers for one payload. Returns (headers dict,
    timestamp): the timestamp is returned so the caller can reuse
    the exact value it signed over."""
    if timestamp is None:
        timestamp = int(time.time())
    signed = f"{timestamp}.".encode() + body
    digest = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return (
        {
            SIGNATURE_HEADER: f"t={timestamp},v1={digest}",
            TIMESTAMP_HEADER: str(timestamp),
        },
        timestamp,
    )


def verify_signature(
    secret: str,
    body: bytes,
    signature_header: str | None,
    timestamp_header: str | None = None,
    tolerance: int = SIGNATURE_TOLERANCE_SECONDS,
    now: int | None = None,
) -> bool:
    """True iff the signature header is well-formed, its timestamp
    is fresh, and its HMAC matches the body. ``timestamp_header``
    (the X-SignSeen-Timestamp value) is accepted as the timestamp
    source when the signature header carries none; when both are
    present they must agree."""
    if not secret or not signature_header:
        return False
    parts = {}
    for item in signature_header.split(","):
        key, _, value = item.strip().partition("=")
        if key and value:
            parts[key] = value
    presented = parts.get("v1")
    stamp = parts.get("t") or timestamp_header
    if not presented or not stamp:
        return False
    if timestamp_header is not None and parts.get("t") is not None:
        if parts["t"] != timestamp_header:
            return False
    try:
        timestamp = int(stamp)
    except (TypeError, ValueError):
        return False
    if now is None:
        now = int(time.time())
    if abs(now - timestamp) > tolerance:
        return False
    expected = hmac.new(
        secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, presented)
