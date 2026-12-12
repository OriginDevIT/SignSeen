"""Shared client-address resolution for rate limiting (#331, #352).

Never trust X-Forwarded-For: proxies append the peer address, so the
first entry is whatever the client claimed, and a spoofed value buys
a fresh rate-limit bucket.

CF-Connecting-IP is trustworthy only when Cloudflare is actually in
front of the deployment, because Cloudflare overwrites it with the
real client address. Without Cloudflare nothing overwrites it, so
any client can forge it and choose its own rate-limit bucket. The
header is therefore honoured only when the operator sets
TRUST_CF_CONNECTING_IP=1 to state that Cloudflare is in front (and
the origin is not reachable around it); the default is off. With
the flag off, or the header absent or blank, the peer address
(REMOTE_ADDR) is used. The value is capped at the longest possible
textual IP address so a forged header cannot make an unbounded
cache key.

The Caddyfile deliberately does not strip CF-Connecting-IP: Caddy
cannot distinguish a forged header from a Cloudflare-set one, and
its @api_cloudflare matcher keys on the header's presence to rebuild
X-Forwarded-For. Stripping it there would break that matcher and
would also remove the header for deployments that legitimately set
the flag. The flag here is the single enforcement point, and the
app never trusts the X-Forwarded-For value Caddy rebuilds from the
header, so a forged header has no effect while the flag is off.
"""

from django.conf import settings

_MAX_IP_LEN = 45  # longest possible textual IP address (IPv6)


def client_ip(request) -> str:
    if getattr(settings, "TRUST_CF_CONNECTING_IP", False):
        connecting = request.META.get("HTTP_CF_CONNECTING_IP", "").strip()
        if connecting:
            return connecting[:_MAX_IP_LEN]
    return request.META.get("REMOTE_ADDR", "")[:_MAX_IP_LEN]
