"""Single sign-on via OpenID Connect (#263).

An organisation configures its identity provider once (see
``apps.accounts.models.SsoProvider`` and the ``configure_sso_provider``
management command); its users then sign in with that provider
instead of a password. The flow is the standard OIDC authorization
code flow with PKCE:

1. The login page lists the active providers; each links to
   ``/api/auth/sso/login/?provider=<id>``, which redirects the
   browser to the provider's authorization endpoint.
2. The provider redirects back to ``/api/auth/sso/callback/`` with a
   code; the backend exchanges it for tokens and verifies the ID
   token's RS256 signature against the provider's JWKS.
3. The account is keyed by the ID token's verified email, exactly
   like Google sign-in: an SSO sign-in for an existing password
   account links to that account (same id, tier, and library)
   instead of creating a duplicate. The provider + subject pair is
   recorded (``SsoIdentity``) so a later sign-in resolves to the same
   account even if the email claim changes shape, and so two
   different provider users can never collide on one account.
4. The browser is redirected to the frontend callback page with a
   session token (or a two-step challenge token, when the account
   has two-step on) in the URL fragment - fragments never leave the
   browser, unlike query strings. The frontend stores the token
   like any other login and clears the fragment from history.

Only RS256 ID tokens are accepted: HS256 would verify against the
client secret, which must never be treated as a signing key. No new
dependencies: discovery, JWKS, and the code exchange use stdlib
urllib, and signature verification uses ``cryptography`` (already
required for two-step). SAML is not implemented here - it needs a
separate XML-security build; the identity table is protocol-agnostic
so a SAML handler can reuse it later.
"""

import base64
import hashlib
import hmac
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

from cryptography.exceptions import InvalidSignature
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from django.conf import settings
from django.core import signing

_STATE_SALT = "signseen-sso-state"
_KDF_SALT = b"signseen-sso-secret-v1"
_KDF_ITERATIONS = 100_000

# Clock skew tolerated when checking the ID token's expiry and
# issued-at (seconds). Providers and this server rarely share a
# clock exactly; 60 seconds is small enough not to matter.
_CLOCK_SKEW_SECONDS = 60


class SsoError(ValueError):
    """Anything that makes an SSO sign-in untrustworthy or
    uncompletable: unreachable provider, bad signature, wrong
    audience, expired token, tampered state. Callers answer with a
    generic failure - the detail is for logs, not the browser."""


# ---------------------------------------------------------------------------
# Client-secret storage: Fernet-encrypted under a key derived from the
# deployment's secret key, following the webhook-signing-secret and
# two-step patterns. Database access alone does not expose it.
# ---------------------------------------------------------------------------

_fernet = None


def _encryption_key() -> bytes:
    configured = getattr(settings, "SSO_ENCRYPTION_KEY", "")
    if configured:
        try:
            raw = base64.urlsafe_b64decode(configured.encode())
        except Exception as exc:
            raise SsoError(
                "SSO_ENCRYPTION_KEY must be a Fernet key "
                "(32 url-safe base64-encoded bytes)"
            ) from exc
        if len(raw) != 32:
            raise SsoError(
                "SSO_ENCRYPTION_KEY must be a Fernet key "
                "(32 url-safe base64-encoded bytes)"
            )
        return raw
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_KDF_SALT,
        iterations=_KDF_ITERATIONS,
    )
    return kdf.derive(settings.SECRET_KEY.encode())


def _fernet_instance() -> Fernet:
    global _fernet
    if _fernet is None:
        _fernet = Fernet(base64.urlsafe_b64encode(_encryption_key()))
    return _fernet


def encrypt_client_secret(raw_secret: str) -> str:
    """The stored form of an OIDC client secret."""
    return _fernet_instance().encrypt(raw_secret.encode()).decode()


def decrypt_client_secret(ciphertext: str) -> str:
    """The raw client secret for a stored ciphertext. Raises
    SsoError when it cannot be decrypted under the current key
    (the encryption key changed - the provider must be
    re-configured)."""
    try:
        return _fernet_instance().decrypt(ciphertext.encode()).decode()
    except (InvalidToken, ValueError, TypeError) as exc:
        raise SsoError("stored SSO client secret cannot be decrypted") from exc


# ---------------------------------------------------------------------------
# HTTP helpers (stdlib only): provider discovery, JWKS, code exchange.
# ---------------------------------------------------------------------------


def _http_get_json(url: str) -> dict:
    """GET a JSON document. Raises SsoError on any failure - a
    provider that cannot be reached is a provider failure, not a
    sign-in failure, and the caller reports it as such."""
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(
            request, timeout=settings.SSO_HTTP_TIMEOUT_SECONDS
        ) as response:
            payload = json.loads(response.read().decode())
    except (urllib.error.URLError, OSError, ValueError, UnicodeDecodeError) as exc:
        raise SsoError(f"could not fetch {url}") from exc
    if not isinstance(payload, dict):
        raise SsoError(f"unexpected response from {url}")
    return payload


def _http_post_form(url: str, data: dict, username: str, password: str) -> dict:
    """POST an application/x-www-form-urlencoded body with HTTP Basic
    auth (the OIDC client authentication method). Raises SsoError on
    any failure, including a non-2xx answer - an invalid code or a
    wrong client secret answers here, and the detail stays in the
    log, not the browser."""
    body = urllib.parse.urlencode(data).encode()
    credentials = base64.b64encode(f"{username}:{password}".encode()).decode()
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Basic {credentials}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(
            request, timeout=settings.SSO_HTTP_TIMEOUT_SECONDS
        ) as response:
            payload = json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        raise SsoError(f"token endpoint refused the code exchange ({exc.code})") from exc
    except (urllib.error.URLError, OSError, ValueError, UnicodeDecodeError) as exc:
        raise SsoError("could not reach the token endpoint") from exc
    if not isinstance(payload, dict):
        raise SsoError("unexpected response from the token endpoint")
    return payload


def discover_provider(provider) -> dict:
    """The provider's OpenID configuration: authorization endpoint,
    token endpoint, JWKS URI. Raises SsoError when discovery fails
    or the document is missing an endpoint."""
    issuer = provider.issuer.rstrip("/")
    config = _http_get_json(f"{issuer}/.well-known/openid-configuration")
    for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not config.get(key):
            raise SsoError(f"provider discovery is missing {key}")
    return config


def fetch_jwks(jwks_uri: str) -> list:
    """The provider's JSON Web Key Set. Raises SsoError when it
    cannot be fetched or carries no keys."""
    payload = _http_get_json(jwks_uri)
    keys = payload.get("keys")
    if not isinstance(keys, list) or not keys:
        raise SsoError("provider JWKS carries no keys")
    return keys


# ---------------------------------------------------------------------------
# Authorization URL (PKCE) and signed state.
# ---------------------------------------------------------------------------


def new_pkce_pair() -> tuple[str, str]:
    """A (code_verifier, code_challenge) pair, S256. The verifier
    travels inside the signed state; the challenge goes to the
    provider, which checks the verifier at the code exchange - a
    stolen code alone cannot be redeemed."""
    verifier = secrets.token_urlsafe(32)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return verifier, challenge


def sign_state(payload: dict) -> str:
    """A tamper-evident, expiring state value for the authorization
    redirect: provider id, nonce, and PKCE verifier. Timestamped,
    so a replayed or stale state is rejected at the callback."""
    signer = signing.TimestampSigner(salt=_STATE_SALT)
    return signer.sign(json.dumps(payload, sort_keys=True))


def unsign_state(value: str) -> dict:
    """The payload for a state value, or SsoError when it is
    tampered with, malformed, or older than SSO_STATE_TTL_SECONDS."""
    signer = signing.TimestampSigner(salt=_STATE_SALT)
    try:
        raw = signer.unsign(value, max_age=settings.SSO_STATE_TTL_SECONDS)
        payload = json.loads(raw)
    except (signing.BadSignature, signing.SignatureExpired, ValueError) as exc:
        raise SsoError("invalid or expired sign-in state") from exc
    if not isinstance(payload, dict):
        raise SsoError("invalid sign-in state")
    return payload


def build_authorization_url(provider, discovery: dict, redirect_uri: str,
                            state: str, nonce: str,
                            code_challenge: str) -> str:
    """The provider authorization URL the browser is sent to."""
    params = {
        "response_type": "code",
        "client_id": provider.client_id,
        "redirect_uri": redirect_uri,
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    return f"{discovery['authorization_endpoint']}?{urllib.parse.urlencode(params)}"


# ---------------------------------------------------------------------------
# Code exchange and ID-token verification.
# ---------------------------------------------------------------------------


def exchange_code(provider, discovery: dict, code: str,
                  code_verifier: str, redirect_uri: str) -> dict:
    """Exchange an authorization code for tokens. The client secret
    is sent only when one is configured (public clients exchange
    without one). Raises SsoError when the exchange fails or the
    response carries no ID token."""
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "code_verifier": code_verifier,
    }
    secret = provider.client_secret or ""
    payload = _http_post_form(
        discovery["token_endpoint"], data, provider.client_id, secret
    )
    if not payload.get("id_token"):
        raise SsoError("token endpoint returned no ID token")
    return payload


def _b64url_decode(segment: str) -> bytes:
    """A base64url segment without padding, as bytes."""
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def _rsa_public_key(jwk: dict):
    """An RSA public key from a JWKS entry (n/e, base64url)."""
    n = int.from_bytes(_b64url_decode(jwk["n"]), "big")
    e = int.from_bytes(_b64url_decode(jwk["e"]), "big")
    return rsa.RSAPublicNumbers(e, n).public_key()


def verify_id_token(provider, id_token: str, nonce: str | None = None,
                    jwks: list | None = None) -> dict:
    """Verify an ID token and return the identity it asserts:
    {"email", "name", "subject"}.

    Checks: three-part JWT, RS256 only, signature against the
    provider's JWKS key for the token's kid, issuer exactly the
    configured issuer, audience the configured client id, not
    expired (with clock-skew tolerance), not issued in the future,
    nonce present and matching the sign-in request, and a subject
    and email present. The email_verified claim must be exactly
    true (#334): account creation, linking, and document claiming
    key on the email address, so an absent or false claim rejects
    the token. Raises SsoError on any failure.
    """
    if not nonce:
        raise SsoError("ID token nonce is required")
    if not isinstance(id_token, str) or id_token.count(".") != 2:
        raise SsoError("malformed ID token")
    header_segment, payload_segment, signature_segment = id_token.split(".")
    try:
        header = json.loads(_b64url_decode(header_segment))
        claims = json.loads(_b64url_decode(payload_segment))
        signature = _b64url_decode(signature_segment)
    except (ValueError, UnicodeDecodeError) as exc:
        raise SsoError("malformed ID token") from exc
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise SsoError("malformed ID token")
    if header.get("alg") != "RS256":
        raise SsoError("ID token is not RS256-signed")
    kid = header.get("kid")
    if not kid:
        raise SsoError("ID token carries no key id")
    if jwks is None:
        discovery = discover_provider(provider)
        jwks = fetch_jwks(discovery["jwks_uri"])
    key = next(
        (entry for entry in jwks if entry.get("kid") == kid), None
    )
    if key is None or key.get("kty") != "RSA":
        raise SsoError("no matching key for the ID token")
    try:
        public_key = _rsa_public_key(key)
        public_key.verify(
            signature,
            f"{header_segment}.{payload_segment}".encode(),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
    except (ValueError, KeyError, InvalidSignature) as exc:
        raise SsoError("ID token signature verification failed") from exc
    issuer = provider.issuer.rstrip("/")
    if (claims.get("iss") or "").rstrip("/") != issuer:
        raise SsoError("ID token issuer does not match the provider")
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    if provider.client_id not in audiences:
        raise SsoError("ID token audience does not match the client id")
    now = time.time()
    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or exp < now - _CLOCK_SKEW_SECONDS:
        raise SsoError("ID token is expired")
    iat = claims.get("iat")
    if isinstance(iat, (int, float)) and iat > now + _CLOCK_SKEW_SECONDS:
        raise SsoError("ID token was issued in the future")
    if not hmac.compare_digest(str(claims.get("nonce") or ""), nonce):
        raise SsoError("ID token nonce does not match the sign-in request")
    subject = claims.get("sub") or ""
    if not subject:
        raise SsoError("ID token carries no subject")
    if claims.get("email_verified") is not True:
        raise SsoError("ID token email is not verified")
    email = (claims.get("email") or "").strip().lower()
    if not email or "@" not in email:
        raise SsoError("ID token carries no email")
    return {
        "email": email,
        "name": claims.get("name") or "",
        "subject": subject,
    }


# ---------------------------------------------------------------------------
# Enforcement: an organisation that configures a provider with
# enforce_sso has its domain's password and Google sign-in refused -
# those accounts must come through the provider. The check is by
# email domain, so it applies to accounts created before enforcement
# was switched on as well as after.
# ---------------------------------------------------------------------------


def enforcing_provider_for_email(email: str):
    """The active enforcing provider for this email's domain, or
    None. Imported here (models only) so the password and Google
    views can use it without importing the SSO views."""
    from .models import SsoProvider

    if not isinstance(email, str) or "@" not in email:
        return None
    domain = email.rsplit("@", 1)[-1].strip().lower()
    if not domain:
        return None
    return (
        SsoProvider.objects.filter(
            is_active=True, enforce_sso=True, domain__iexact=domain
        )
        .order_by("name")
        .first()
    )
