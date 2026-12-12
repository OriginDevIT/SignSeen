"""Client-address resolution and the proxy trust flags (#352, #360)."""

from types import SimpleNamespace

from django.test import override_settings

from .client_ip import client_ip


def _request(**meta):
    return SimpleNamespace(META=meta)


@override_settings(TRUST_CF_CONNECTING_IP=False)
def test_flag_off_ignores_forged_cf_connecting_ip():
    request = _request(
        REMOTE_ADDR="10.0.0.1", HTTP_CF_CONNECTING_IP="1.2.3.4"
    )
    assert client_ip(request) == "10.0.0.1"


@override_settings(TRUST_CF_CONNECTING_IP=False)
def test_flag_off_rotating_forged_header_keeps_one_bucket():
    # Each forged value would have been a fresh rate-limit bucket
    # before the flag; all of them now resolve to the peer address.
    for forged in ("1.2.3.4", "5.6.7.8", "9.10.11.12"):
        request = _request(
            REMOTE_ADDR="10.0.0.1", HTTP_CF_CONNECTING_IP=forged
        )
        assert client_ip(request) == "10.0.0.1"


@override_settings(TRUST_CF_CONNECTING_IP=True)
def test_flag_on_honours_cf_connecting_ip():
    request = _request(
        REMOTE_ADDR="10.0.0.1", HTTP_CF_CONNECTING_IP="1.2.3.4"
    )
    assert client_ip(request) == "1.2.3.4"


@override_settings(TRUST_CF_CONNECTING_IP=True)
def test_flag_on_falls_back_when_header_absent_or_blank():
    assert client_ip(_request(REMOTE_ADDR="10.0.0.1")) == "10.0.0.1"
    blank = _request(REMOTE_ADDR="10.0.0.1", HTTP_CF_CONNECTING_IP="  ")
    assert client_ip(blank) == "10.0.0.1"


@override_settings(TRUST_CF_CONNECTING_IP=False)
def test_flag_off_falls_back_to_peer_address():
    assert client_ip(_request(REMOTE_ADDR="10.0.0.1")) == "10.0.0.1"
    assert client_ip(_request()) == ""


@override_settings(TRUST_CF_CONNECTING_IP=True)
def test_flag_on_caps_header_length():
    request = _request(
        REMOTE_ADDR="10.0.0.1",
        HTTP_CF_CONNECTING_IP="203.0.113." + "1" * 100,
    )
    assert len(client_ip(request)) == 45


@override_settings(
    TRUST_CF_CONNECTING_IP=False, TRUST_PROXY_FORWARDED_FOR=False
)
def test_forwarded_for_flag_off_ignores_header():
    request = _request(
        REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.5"
    )
    assert client_ip(request) == "10.0.0.1"


@override_settings(
    TRUST_CF_CONNECTING_IP=False, TRUST_PROXY_FORWARDED_FOR=True
)
def test_forwarded_for_flag_on_honours_single_ipv4():
    request = _request(
        REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.5"
    )
    assert client_ip(request) == "203.0.113.5"


@override_settings(
    TRUST_CF_CONNECTING_IP=False, TRUST_PROXY_FORWARDED_FOR=True
)
def test_forwarded_for_flag_on_honours_single_ipv6():
    request = _request(
        REMOTE_ADDR="10.0.0.1",
        HTTP_X_FORWARDED_FOR="2001:0db8:0000:0000:0000:0000:0000:0001",
    )
    # Canonical form, so equivalent spellings share one bucket.
    assert client_ip(request) == "2001:db8::1"


@override_settings(
    TRUST_CF_CONNECTING_IP=False, TRUST_PROXY_FORWARDED_FOR=True
)
def test_forwarded_for_flag_on_rejects_multi_value_chain():
    # A chain means an appending proxy (or a client-seeded header),
    # not the single overwritten value the flag attests to.
    for chain in (
        "203.0.113.5, 10.0.0.1",
        "203.0.113.5,10.0.0.1",
        "203.0.113.5, 198.51.100.9, 10.0.0.1",
    ):
        request = _request(
            REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR=chain
        )
        assert client_ip(request) == "10.0.0.1"


@override_settings(
    TRUST_CF_CONNECTING_IP=False, TRUST_PROXY_FORWARDED_FOR=True
)
def test_forwarded_for_flag_on_rejects_garbage():
    for garbage in (
        "not-an-ip",
        "999.1.1.1",
        "203.0.113.5:443",
        "fe80::1%eth0",
        "203.0.113." + "1" * 100,
        "",
        "  ",
    ):
        request = _request(
            REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR=garbage
        )
        assert client_ip(request) == "10.0.0.1"


@override_settings(
    TRUST_CF_CONNECTING_IP=False, TRUST_PROXY_FORWARDED_FOR=True
)
def test_forwarded_for_buckets_differ_per_address():
    first = _request(
        REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.5"
    )
    second = _request(
        REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="198.51.100.9"
    )
    assert client_ip(first) != client_ip(second)


@override_settings(
    TRUST_CF_CONNECTING_IP=True, TRUST_PROXY_FORWARDED_FOR=True
)
def test_cf_connecting_ip_takes_precedence_over_forwarded_for():
    request = _request(
        REMOTE_ADDR="10.0.0.1",
        HTTP_CF_CONNECTING_IP="203.0.113.5",
        HTTP_X_FORWARDED_FOR="198.51.100.9",
    )
    assert client_ip(request) == "203.0.113.5"
    # With the Cloudflare header absent or blank, the forwarded
    # value is next in line.
    absent = _request(
        REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="198.51.100.9"
    )
    assert client_ip(absent) == "198.51.100.9"
    blank = _request(
        REMOTE_ADDR="10.0.0.1",
        HTTP_CF_CONNECTING_IP="  ",
        HTTP_X_FORWARDED_FOR="198.51.100.9",
    )
    assert client_ip(blank) == "198.51.100.9"


@override_settings(
    TRUST_CF_CONNECTING_IP=False, TRUST_PROXY_FORWARDED_FOR=True
)
def test_forwarded_for_echoing_untrusted_cf_header_is_rejected():
    # The bundled proxy copies CF-Connecting-IP into
    # X-Forwarded-For whenever the header is present. Without the
    # Cloudflare flag that copy attests to nothing: a client can
    # forge the header and would otherwise choose its own bucket.
    request = _request(
        REMOTE_ADDR="10.0.0.1",
        HTTP_CF_CONNECTING_IP="203.0.113.5",
        HTTP_X_FORWARDED_FOR="203.0.113.5",
    )
    assert client_ip(request) == "10.0.0.1"
    # Equivalent spellings of the same address are still an echo.
    ipv6 = _request(
        REMOTE_ADDR="10.0.0.1",
        HTTP_CF_CONNECTING_IP="2001:db8::1",
        HTTP_X_FORWARDED_FOR="2001:0db8:0000:0000:0000:0000:0000:0001",
    )
    assert client_ip(ipv6) == "10.0.0.1"
    # A forwarded value the proxy wrote itself (the peer address,
    # differing from any forged header) is still honoured.
    peer = _request(
        REMOTE_ADDR="10.0.0.1",
        HTTP_CF_CONNECTING_IP="203.0.113.5",
        HTTP_X_FORWARDED_FOR="198.51.100.9",
    )
    assert client_ip(peer) == "198.51.100.9"
