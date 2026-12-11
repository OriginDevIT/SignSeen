"""Client-address resolution and the CF-Connecting-IP trust flag (#352)."""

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
