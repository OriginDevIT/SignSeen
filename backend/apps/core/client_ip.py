"""Shared client-address resolution for rate limiting (#331, #352, #360).

Resolution order, first match wins:

1. CF-Connecting-IP, only when TRUST_CF_CONNECTING_IP=1.
2. X-Forwarded-For, only when TRUST_PROXY_FORWARDED_FOR=1 and the
   value parses as exactly one IP address.
3. REMOTE_ADDR, the peer address of the connection.

CF-Connecting-IP is trustworthy only when Cloudflare is actually in
front of the deployment, because Cloudflare overwrites it with the
real client address. Without Cloudflare nothing overwrites it, so
any client can forge it and choose its own rate-limit bucket. The
header is therefore honoured only when the operator sets
TRUST_CF_CONNECTING_IP=1 to state that Cloudflare is in front (and
the origin is not reachable around it); the default is off.

X-Forwarded-For is trustworthy only when the proxy in front of the
API overwrites it with a single value instead of appending to a
client-supplied chain. The bundled Caddyfile does that for /api/*
requests (header_up replaces the header), so the bundled compose
overlays set TRUST_PROXY_FORWARDED_FOR=1. The code default is off:
an API reachable directly, or behind a proxy that appends, must
never trust the header, because the first entry of a client-seeded
chain is whatever the client claimed. Even with the flag on, the
value is accepted only when it parses as exactly one IP address;
multi-value chains and unparsable values fall back to REMOTE_ADDR.

One echo case is rejected even with the forwarded-for flag on: the
bundled Caddyfile copies CF-Connecting-IP into X-Forwarded-For
whenever the header is present, and Caddy cannot distinguish a
forged header from a Cloudflare-set one. When the Cloudflare flag
is off, an X-Forwarded-For value that merely echoes the
CF-Connecting-IP header on the same request therefore carries no
proxy attestation and falls back to REMOTE_ADDR. A deployment
behind Cloudflare sets TRUST_CF_CONNECTING_IP=1, which takes
precedence, so the echo guard never applies there.

Precedence when both flags are on: CF-Connecting-IP wins. It is
written directly by the Cloudflare edge, while X-Forwarded-For may
have been rewritten by an intermediate proxy to that proxy's peer
address (for example the Cloudflare edge address itself), so the
Cloudflare header is the authoritative client address.

Values are capped at the longest possible textual IP address so a
forged header cannot make an unbounded cache key.
"""

import ipaddress

from django.conf import settings

_MAX_IP_LEN = 45  # longest possible textual IP address (IPv6)


def _parse_single_ip(value: str):
    """Return the canonical form of value if it is one IP address.

    Returns None for blank, overlong, multi-value, or unparsable
    input. A scope identifier (the "%zone" suffix on an IPv6
    address) is rejected: it is not part of a client address and
    would let one client mint many buckets.
    """
    value = value.strip()
    if not value or len(value) > _MAX_IP_LEN or "%" in value:
        return None
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def client_ip(request) -> str:
    trust_cf = getattr(settings, "TRUST_CF_CONNECTING_IP", False)
    if trust_cf:
        connecting = request.META.get("HTTP_CF_CONNECTING_IP", "").strip()
        if connecting:
            return connecting[:_MAX_IP_LEN]
    if getattr(settings, "TRUST_PROXY_FORWARDED_FOR", False):
        forwarded = _parse_single_ip(
            request.META.get("HTTP_X_FORWARDED_FOR", "")
        )
        if forwarded is not None:
            connecting = _parse_single_ip(
                request.META.get("HTTP_CF_CONNECTING_IP", "")
            )
            if trust_cf or connecting != forwarded:
                return forwarded
            # X-Forwarded-For only echoes an untrusted
            # CF-Connecting-IP header (see module docstring):
            # fall through to the peer address.
    return request.META.get("REMOTE_ADDR", "")[:_MAX_IP_LEN]
