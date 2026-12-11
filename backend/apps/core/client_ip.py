"""Shared client-address resolution for rate limiting (#331).

Never trust X-Forwarded-For: proxies append the peer address, so the
first entry is whatever the client claimed, and a spoofed value buys
a fresh rate-limit bucket. Cloudflare overwrites CF-Connecting-IP
with the real client address, so prefer it; direct connections fall
back to the peer address (REMOTE_ADDR). The value is capped at the
longest possible textual IP address so a forged header cannot make
an unbounded cache key.
"""

_MAX_IP_LEN = 45  # longest possible textual IP address (IPv6)


def client_ip(request) -> str:
    connecting = request.META.get("HTTP_CF_CONNECTING_IP", "").strip()
    if connecting:
        return connecting[:_MAX_IP_LEN]
    return request.META.get("REMOTE_ADDR", "")[:_MAX_IP_LEN]
