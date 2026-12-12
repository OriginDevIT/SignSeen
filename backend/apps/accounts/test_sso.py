"""Single sign-on via OpenID Connect (#263).

The provider's HTTP calls (discovery, code exchange, ID-token
verification) are stubbed at the sso_views boundary, exactly like
the Google tests stub verify_google_id_token - no test here talks
to a real identity provider. The one place real cryptography runs
is verify_id_token itself, exercised with a locally minted RS256
token and a JWKS built from its public key.
"""

import base64
import hashlib
import json
import time
import urllib.parse

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.core.management import call_command
from django.urls import reverse
from rest_framework.authtoken.models import Token

from apps.accounts.models import Account, SsoIdentity, SsoProvider
from apps.accounts.sso import (
    SsoError,
    sign_state,
    verify_id_token,
)

ISSUER = "https://idp.example"
CLIENT_ID = "client-1"
DISCOVERY = {
    "authorization_endpoint": "https://idp.example/authorize",
    "token_endpoint": "https://idp.example/token",
    "jwks_uri": "https://idp.example/.well-known/jwks.json",
}


@pytest.fixture
def provider(db):
    return SsoProvider.objects.create(
        name="Acme Corp", issuer=ISSUER, client_id=CLIENT_ID
    )


@pytest.fixture
def enforcing_provider(db):
    return SsoProvider.objects.create(
        name="Enforced Org",
        issuer="https://enforced.example",
        client_id="client-enforced",
        domain="enforced.example",
        enforce_sso=True,
    )


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _mint_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _jwks(private_key, kid="key-1"):
    numbers = private_key.public_key().public_numbers()
    return [
        {
            "kty": "RSA",
            "kid": kid,
            "n": _b64(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
            "e": _b64(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")),
        }
    ]


def _mint_token(private_key, claims, kid="key-1", alg="RS256"):
    header = {"alg": alg, "typ": "JWT", "kid": kid}
    segments = [
        _b64(json.dumps(header).encode()),
        _b64(json.dumps(claims).encode()),
    ]
    signing_input = ".".join(segments).encode()
    if alg == "RS256":
        signature = private_key.sign(
            signing_input, padding.PKCS1v15(), hashes.SHA256()
        )
    else:
        signature = b"not-a-real-signature"
    return ".".join(segments + [_b64(signature)])


def _claims(**overrides):
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": CLIENT_ID,
        "exp": now + 300,
        "iat": now,
        "sub": "subject-1",
        "email": "sso@example.com",
        "email_verified": True,
        "name": "SSO User",
        "nonce": "nonce-1",
    }
    claims.update(overrides)
    return claims


def _redirect_params(response):
    """The fragment parameters of a redirect Location (#334). The
    query string must stay empty - tokens never ride in it."""
    location = response["Location"]
    parsed = urllib.parse.urlparse(location)
    assert parsed.query == ""
    return urllib.parse.parse_qs(parsed.fragment)


def _stub_provider_calls(monkeypatch, identity=None, token="id-token"):
    monkeypatch.setattr(
        "apps.accounts.sso_views.discover_provider", lambda p: DISCOVERY
    )
    monkeypatch.setattr(
        "apps.accounts.sso_views.exchange_code",
        lambda *args, **kwargs: {"id_token": token},
    )
    if identity is not None:
        monkeypatch.setattr(
            "apps.accounts.sso_views.verify_id_token",
            lambda *args, **kwargs: identity,
        )


def _callback_url(provider, nonce="nonce-1"):
    state = sign_state(
        {
            "provider_id": str(provider.id),
            "nonce": nonce,
            "code_verifier": "verifier-1",
        }
    )
    return f"/api/auth/sso/callback/?code=auth-code&state={state}"


# ---------------------------------------------------------------------------
# Provider list
# ---------------------------------------------------------------------------


def test_sso_providers_lists_active_only(client, provider, db):
    SsoProvider.objects.create(
        name="Hidden", issuer="https://hidden.example", client_id="c2",
        is_active=False,
    )
    response = client.get("/api/auth/sso/providers/")
    assert response.status_code == 200
    assert response.json() == [
        {"id": str(provider.id), "name": "Acme Corp", "domain": ""}
    ]


def test_sso_providers_empty_when_none_configured(client, db):
    assert client.get("/api/auth/sso/providers/").json() == []


# ---------------------------------------------------------------------------
# Authorization redirect
# ---------------------------------------------------------------------------


def test_sso_login_redirects_to_provider(client, provider, monkeypatch):
    monkeypatch.setattr(
        "apps.accounts.sso_views.discover_provider", lambda p: DISCOVERY
    )
    response = client.get(f"/api/auth/sso/login/?provider={provider.id}")
    assert response.status_code == 302
    location = response["Location"]
    assert location.startswith("https://idp.example/authorize?")
    params = urllib.parse.parse_qs(urllib.parse.urlparse(location).query)
    assert params["response_type"] == ["code"]
    assert params["client_id"] == [CLIENT_ID]
    assert params["scope"] == ["openid email profile"]
    assert params["code_challenge_method"] == ["S256"]
    assert params["redirect_uri"] == [
        "http://testserver/api/auth/sso/callback/"
    ]
    # The state round-trips: provider, nonce, and PKCE verifier are
    # inside, and the challenge is the S256 of the verifier.
    from apps.accounts.sso import unsign_state

    state = unsign_state(params["state"][0])
    assert state["provider_id"] == str(provider.id)
    assert state["nonce"] == params["nonce"][0]
    expected_challenge = _b64(
        hashlib.sha256(state["code_verifier"].encode()).digest()
    )
    assert params["code_challenge"] == [expected_challenge]


def test_sso_login_unknown_provider_is_404(client, db):
    response = client.get("/api/auth/sso/login/?provider=00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404


def test_sso_login_inactive_provider_is_404(client, provider):
    provider.is_active = False
    provider.save()
    response = client.get(f"/api/auth/sso/login/?provider={provider.id}")
    assert response.status_code == 404


def test_sso_login_unreachable_provider_is_502(client, provider, monkeypatch):
    def _boom(p):
        raise SsoError("down")

    monkeypatch.setattr("apps.accounts.sso_views.discover_provider", _boom)
    response = client.get(f"/api/auth/sso/login/?provider={provider.id}")
    assert response.status_code == 502


# ---------------------------------------------------------------------------
# Callback: account resolution
# ---------------------------------------------------------------------------


def test_sso_callback_creates_account_and_returns_token(
    client, provider, monkeypatch
):
    _stub_provider_calls(
        monkeypatch,
        identity={
            "email": "new@example.com",
            "name": "New User",
            "subject": "subject-9",
        },
    )
    response = client.get(_callback_url(provider))
    assert response.status_code == 302
    params = _redirect_params(response)
    assert params["token"]
    token = Token.objects.get(key=params["token"][0])
    assert token.user.email == "new@example.com"
    assert token.user.name == "New User"
    # Unusable password: the account can set one via password reset.
    assert not token.user.has_usable_password()
    identity = SsoIdentity.objects.get(
        provider=provider, subject="subject-9"
    )
    assert identity.account_id == token.user_id
    assert Account.objects.filter(email="new@example.com").count() == 1


def test_sso_callback_links_existing_password_account(
    client, provider, monkeypatch
):
    account = Account.objects.create_user(
        email="a@example.com", password="long-password-1"
    )
    _stub_provider_calls(
        monkeypatch,
        identity={
            "email": "a@example.com",
            "name": "SSO Name",
            "subject": "subject-2",
        },
    )
    response = client.get(_callback_url(provider))
    assert response.status_code == 302
    params = _redirect_params(response)
    token = Token.objects.get(key=params["token"][0])
    # Same account, no duplicate - and the existing name is kept,
    # like Google sign-in.
    assert token.user_id == account.id
    assert token.user.name == ""
    assert Account.objects.filter(email="a@example.com").count() == 1
    assert SsoIdentity.objects.filter(
        provider=provider, account=account, subject="subject-2"
    ).exists()


def test_sso_callback_second_sign_in_resolves_via_identity(
    client, provider, monkeypatch
):
    account = Account.objects.create_user(email="a@example.com")
    SsoIdentity.objects.create(
        account=account, provider=provider, subject="subject-3"
    )
    _stub_provider_calls(
        monkeypatch,
        identity={
            "email": "a@example.com",
            "name": "Changed Name",
            "subject": "subject-3",
        },
    )
    response = client.get(_callback_url(provider))
    params = _redirect_params(response)
    token = Token.objects.get(key=params["token"][0])
    assert token.user_id == account.id


def test_sso_callback_two_step_account_returns_challenge(
    client, provider, monkeypatch
):
    account = Account.objects.create_user(email="a@example.com")
    account.two_step_enabled = True
    account.totp_secret = "x"
    account.save()
    _stub_provider_calls(
        monkeypatch,
        identity={
            "email": "a@example.com",
            "name": "",
            "subject": "subject-4",
        },
    )
    response = client.get(_callback_url(provider))
    assert response.status_code == 302
    params = _redirect_params(response)
    assert "token" not in params
    assert params["challenge_token"]
    # The challenge redeems through the normal second step.
    from apps.accounts.two_step import consume_challenge

    assert consume_challenge(params["challenge_token"][0]) == str(account.id)


def test_sso_callback_two_step_lockout_issues_no_challenge(
    client, provider, monkeypatch
):
    """The per-account second-factor lockout (#365) gates the SSO
    path too: while it is in force the callback redirects with an
    error and mints neither a session token nor a challenge."""
    from datetime import timedelta

    from django.utils import timezone

    account = Account.objects.create_user(email="a@example.com")
    account.two_step_enabled = True
    account.totp_secret = "encrypted-placeholder"
    account.two_step_locked_until = timezone.now() + timedelta(seconds=900)
    account.save()
    _stub_provider_calls(
        monkeypatch,
        identity={
            "email": "a@example.com",
            "name": "",
            "subject": "subject-locked",
        },
    )
    response = client.get(_callback_url(provider))
    assert response.status_code == 302
    params = _redirect_params(response)
    assert "token" not in params
    assert "challenge_token" not in params
    assert "too many failed verification attempts" in params["error"][0]


def test_sso_callback_rejects_email_reassigned_to_linked_identity(
    client, provider, monkeypatch
):
    account = Account.objects.create_user(email="a@example.com")
    SsoIdentity.objects.create(
        account=account, provider=provider, subject="subject-5"
    )
    _stub_provider_calls(
        monkeypatch,
        identity={
            "email": "someone-else@example.com",
            "name": "",
            "subject": "subject-5",
        },
    )
    response = client.get(_callback_url(provider))
    assert response.status_code == 302
    params = _redirect_params(response)
    assert "token" not in params
    assert params["error"]
    assert Account.objects.filter(
        email="someone-else@example.com"
    ).count() == 0


def test_sso_callback_rejects_second_subject_for_same_account(
    client, provider, monkeypatch
):
    account = Account.objects.create_user(email="a@example.com")
    SsoIdentity.objects.create(
        account=account, provider=provider, subject="subject-6"
    )
    _stub_provider_calls(
        monkeypatch,
        identity={
            "email": "a@example.com",
            "name": "",
            "subject": "subject-other",
        },
    )
    response = client.get(_callback_url(provider))
    params = _redirect_params(response)
    assert "token" not in params
    assert params["error"]
    assert SsoIdentity.objects.filter(account=account).count() == 1


def test_sso_callback_bad_state_redirects_with_error(
    client, provider, monkeypatch
):
    _stub_provider_calls(monkeypatch, identity={})
    response = client.get(
        "/api/auth/sso/callback/?code=auth-code&state=tampered"
    )
    assert response.status_code == 302
    assert _redirect_params(response)["error"]


def test_sso_callback_missing_code_redirects_with_error(client, provider):
    state = sign_state(
        {"provider_id": str(provider.id), "nonce": "n", "code_verifier": "v"}
    )
    response = client.get(f"/api/auth/sso/callback/?state={state}")
    assert response.status_code == 302
    assert _redirect_params(response)["error"]


def test_sso_callback_provider_refusal_redirects_with_error(
    client, provider
):
    response = client.get(
        "/api/auth/sso/callback/?error=access_denied"
    )
    assert response.status_code == 302
    assert _redirect_params(response)["error"]


def test_sso_callback_unverified_identity_redirects_with_error(
    client, provider, monkeypatch
):
    def _boom(*args, **kwargs):
        raise SsoError("not verified")

    monkeypatch.setattr(
        "apps.accounts.sso_views.discover_provider", lambda p: DISCOVERY
    )
    monkeypatch.setattr(
        "apps.accounts.sso_views.exchange_code",
        lambda *args, **kwargs: {"id_token": "x"},
    )
    monkeypatch.setattr("apps.accounts.sso_views.verify_id_token", _boom)
    response = client.get(_callback_url(provider))
    assert response.status_code == 302
    params = _redirect_params(response)
    assert "token" not in params
    assert params["error"]


# ---------------------------------------------------------------------------
# Enforcement
# ---------------------------------------------------------------------------


def test_password_login_refused_for_enforced_domain(
    client, enforcing_provider
):
    Account.objects.create_user(
        email="user@enforced.example", password="long-password-1"
    )
    response = client.post(
        "/api/auth/login/",
        {"email": "user@enforced.example", "password": "long-password-1"},
        format="json",
    )
    assert response.status_code == 403
    assert "Enforced Org" in response.json()["error"]
    assert "token" not in response.json()


def test_password_login_still_works_outside_enforced_domain(
    client, enforcing_provider
):
    Account.objects.create_user(
        email="user@other.example", password="long-password-1"
    )
    response = client.post(
        "/api/auth/login/",
        {"email": "user@other.example", "password": "long-password-1"},
        format="json",
    )
    assert response.status_code == 200
    assert response.json()["token"]


def test_google_login_refused_for_enforced_domain(
    client, enforcing_provider, monkeypatch, settings
):
    settings.GOOGLE_OAUTH_CLIENT_ID = "client-123"
    monkeypatch.setattr(
        "apps.accounts.views.verify_google_id_token",
        lambda token: {"email": "user@enforced.example", "name": "U"},
    )
    response = client.post(
        "/api/auth/google/", {"id_token": "fake"}, format="json"
    )
    assert response.status_code == 403
    assert "Enforced Org" in response.json()["error"]


def test_sso_via_other_provider_refused_for_enforced_domain(
    client, provider, enforcing_provider, monkeypatch
):
    _stub_provider_calls(
        monkeypatch,
        identity={
            "email": "user@enforced.example",
            "name": "",
            "subject": "subject-7",
        },
    )
    response = client.get(_callback_url(provider))
    params = _redirect_params(response)
    assert "token" not in params
    assert params["error"]
    assert Account.objects.filter(email="user@enforced.example").count() == 0


def test_sso_via_enforcing_provider_works(
    client, enforcing_provider, monkeypatch
):
    _stub_provider_calls(
        monkeypatch,
        identity={
            "email": "user@enforced.example",
            "name": "",
            "subject": "subject-8",
        },
    )
    response = client.get(_callback_url(enforcing_provider))
    params = _redirect_params(response)
    assert params["token"]
    assert SsoIdentity.objects.filter(
        provider=enforcing_provider, subject="subject-8"
    ).exists()


# ---------------------------------------------------------------------------
# ID-token verification (real RS256)
# ---------------------------------------------------------------------------


def test_verify_id_token_accepts_valid_token(provider):
    key = _mint_key()
    token = _mint_token(key, _claims())
    identity = verify_id_token(provider, token, nonce="nonce-1", jwks=_jwks(key))
    assert identity == {
        "email": "sso@example.com",
        "name": "SSO User",
        "subject": "subject-1",
    }


def test_verify_id_token_rejects_missing_email_verified(provider):
    # Account creation, linking, and claiming key on the email
    # address (#334): an absent claim is not an assertion.
    key = _mint_key()
    claims = _claims()
    del claims["email_verified"]
    token = _mint_token(key, claims)
    with pytest.raises(SsoError):
        verify_id_token(provider, token, nonce="nonce-1", jwks=_jwks(key))


def test_verify_id_token_requires_nonce(provider):
    key = _mint_key()
    token = _mint_token(key, _claims())
    # No nonce supplied for the request: no bypass.
    with pytest.raises(SsoError):
        verify_id_token(provider, token, jwks=_jwks(key))
    with pytest.raises(SsoError):
        verify_id_token(provider, token, nonce=None, jwks=_jwks(key))
    with pytest.raises(SsoError):
        verify_id_token(provider, token, nonce="", jwks=_jwks(key))
    # A token without a nonce claim never matches.
    claims = _claims()
    del claims["nonce"]
    token = _mint_token(key, claims)
    with pytest.raises(SsoError):
        verify_id_token(provider, token, nonce="nonce-1", jwks=_jwks(key))


@pytest.mark.parametrize(
    "mutate",
    [
        lambda c: c.update(exp=int(time.time()) - 120),
        lambda c: c.update(iss="https://other.example"),
        lambda c: c.update(aud="other-client"),
        lambda c: c.update(email_verified=False),
        lambda c: c.update(email=""),
        lambda c: c.update(sub=""),
        lambda c: c.update(nonce="wrong-nonce"),
    ],
)
def test_verify_id_token_rejects_bad_claims(provider, mutate):
    key = _mint_key()
    claims = _claims()
    mutate(claims)
    token = _mint_token(key, claims)
    with pytest.raises(SsoError):
        verify_id_token(provider, token, nonce="nonce-1", jwks=_jwks(key))


def test_verify_id_token_rejects_wrong_key(provider):
    key = _mint_key()
    other_key = _mint_key()
    token = _mint_token(key, _claims())
    with pytest.raises(SsoError):
        verify_id_token(provider, token, nonce="nonce-1", jwks=_jwks(other_key))


def test_verify_id_token_rejects_tampered_payload(provider):
    key = _mint_key()
    token = _mint_token(key, _claims())
    header, payload, signature = token.split(".")
    tampered_payload = _b64(
        json.dumps(_claims(email="victim@example.com")).encode()
    )
    with pytest.raises(SsoError):
        verify_id_token(
            provider,
            f"{header}.{tampered_payload}.{signature}",
            nonce="nonce-1",
            jwks=_jwks(key),
        )


def test_verify_id_token_rejects_non_rs256(provider):
    key = _mint_key()
    token = _mint_token(key, _claims(), alg="HS256")
    with pytest.raises(SsoError):
        verify_id_token(provider, token, nonce="nonce-1", jwks=_jwks(key))


# ---------------------------------------------------------------------------
# Client-secret storage and the management command
# ---------------------------------------------------------------------------


def test_client_secret_round_trip(provider):
    provider.set_client_secret("super-secret")
    provider.save()
    assert provider.client_secret_encrypted
    assert provider.client_secret_encrypted != "super-secret"
    assert SsoProvider.objects.get(pk=provider.pk).client_secret == (
        "super-secret"
    )


def test_configure_sso_provider_creates_and_updates(db):
    call_command(
        "configure_sso_provider",
        "--issuer", "https://login.example",
        "--name", "Login Co",
        "--client-id", "cid",
        "--client-secret", "s3cret",
        "--domain", "login.example",
    )
    created = SsoProvider.objects.get(issuer="https://login.example")
    assert created.name == "Login Co"
    assert created.client_secret == "s3cret"
    assert created.domain == "login.example"
    assert created.enforce_sso is False
    # Re-running updates instead of duplicating.
    call_command(
        "configure_sso_provider",
        "--issuer", "https://login.example",
        "--name", "Login Co Renamed",
        "--enforce",
    )
    assert SsoProvider.objects.filter(issuer="https://login.example").count() == 1
    updated = SsoProvider.objects.get(issuer="https://login.example")
    assert updated.name == "Login Co Renamed"
    assert updated.enforce_sso is True
    assert updated.client_secret == "s3cret"


def test_configure_sso_provider_enforce_needs_domain(db):
    with pytest.raises(Exception):
        call_command(
            "configure_sso_provider",
            "--issuer", "https://login.example",
            "--name", "Login Co",
            "--client-id", "cid",
            "--enforce",
        )
    assert SsoProvider.objects.count() == 0


def test_configure_sso_provider_requires_name_and_client_id(db):
    with pytest.raises(Exception):
        call_command("configure_sso_provider", "--issuer", "https://x.example")
    assert SsoProvider.objects.count() == 0
