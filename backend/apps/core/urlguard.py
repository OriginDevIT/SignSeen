"""Shared SSRF guard for server-side URL fetching.

Every URL the server is asked to fetch - a page to render, a webhook
receiver to POST to - must resolve only to public addresses.
Loopback, private, link-local (cloud metadata lives there),
multicast, reserved, and unspecified addresses are refused, as is
any address that is not globally routable (shared address space,
documentation ranges).

Local development against a local server can opt out with
URL_FETCH_ALLOW_PRIVATE=1; never set that in production. Residual
risk: DNS answers can change between this check and the fetch
(rebinding); the self-hosting guide recommends egress firewall
rules as the outer layer.
"""

import ipaddress
import socket
from urllib.parse import urlparse

from django.conf import settings


class PublicURLError(ValueError):
    """The URL is not a fetchable public address. ``reason`` is a
    stable category callers can surface without leaking resolver or
    network detail: ``invalid``, ``unresolvable``, or
    ``non_public``."""

    def __init__(self, message: str, reason: str = "invalid"):
        super().__init__(message)
        self.reason = reason


def _is_public(ip) -> bool:
    return ip.is_global and not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_public_url(url: str, *, allow_unresolvable: bool = False) -> None:
    """Raise PublicURLError unless ``url`` is http(s) and every
    address its host resolves to is public.

    With ``allow_unresolvable``, a hostname that does not resolve
    yet passes - registration-time validation uses this so an
    endpoint can be registered before its DNS propagates; the
    fetch-time check stays strict and refuses until it resolves to
    a public address. IP-literal hosts are checked directly and
    never pass as unresolvable.
    """
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise PublicURLError("url must be an http(s) address")
    if getattr(settings, "URL_FETCH_ALLOW_PRIVATE", False):
        return
    hostname = parsed.hostname
    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        literal = None
    if literal is not None:
        if not _is_public(literal):
            raise PublicURLError(
                "url must point to a public address", reason="non_public"
            )
        return
    try:
        infos = socket.getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP)
    except OSError:
        if allow_unresolvable:
            return
        raise PublicURLError(
            "url host could not be resolved", reason="unresolvable"
        )
    if not infos:
        if allow_unresolvable:
            return
        raise PublicURLError(
            "url host could not be resolved", reason="unresolvable"
        )
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not _is_public(ip):
            raise PublicURLError(
                "url must point to a public address", reason="non_public"
            )
