"""Two-step authentication (TOTP + recovery codes) (#264).

An account enables a second factor - a TOTP authenticator app - and
must then present it at every sign-in (password or Google). The TOTP
secret is stored Fernet-encrypted under a key derived from the
deployment's secret key, following the webhook-signing-secret pattern
in ``apps.webhooks.crypto``: database access alone does not expose
it. Recovery codes are the fallback for a lost authenticator: ten
single-use codes, stored as SHA-256 hashes (the plaintext is shown
once, at creation), usable at sign-in and to disable two-step.

Sign-in with two-step enabled is a two-call flow: the first call
(password or Google) verifies the first factor and returns a
short-lived, single-use challenge token; the second call presents
the TOTP code (or a recovery code) with that token and receives the
session token. Challenge tokens live in the cache, not the database,
and allow only a few attempts before they are invalidated.
"""

import base64
import hashlib
import hmac
import secrets
import string

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured

ISSUER_NAME = "SignSeen"

RECOVERY_CODE_COUNT = 10
# Recovery codes are three groups of four characters from an
# unambiguous alphabet (no 0/O, 1/I/l): 12 characters, ~59 bits.
_RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_RECOVERY_GROUP = 4

_KDF_SALT = b"signseen-two-step-secret-v1"
_KDF_ITERATIONS = 100_000

_fernet = None


def _encryption_key() -> bytes:
    """A Fernet key (32 url-safe base64 bytes). A deployment-set
    TWO_STEP_ENCRYPTION_KEY wins; otherwise derive one from
    SECRET_KEY so self-hosted installs work with no extra setup."""
    configured = getattr(settings, "TWO_STEP_ENCRYPTION_KEY", "")
    if configured:
        try:
            raw = base64.urlsafe_b64decode(configured.encode())
        except Exception:
            raise ImproperlyConfigured(
                "TWO_STEP_ENCRYPTION_KEY must be a Fernet key "
                "(32 url-safe base64-encoded bytes)"
            )
        if len(raw) != 32:
            raise ImproperlyConfigured(
                "TWO_STEP_ENCRYPTION_KEY must be a Fernet key "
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


def encrypt_totp_secret(raw_secret: str) -> str:
    """The stored form of a TOTP secret (base32)."""
    return _fernet_instance().encrypt(raw_secret.encode()).decode()


def decrypt_totp_secret(ciphertext: str) -> str:
    """The raw secret for a stored ciphertext. Raises ValueError
    when the ciphertext cannot be decrypted under the current key
    (the encryption key changed - the account must re-run setup)."""
    try:
        return _fernet_instance().decrypt(ciphertext.encode()).decode()
    except (InvalidToken, ValueError, TypeError) as exc:
        raise ValueError("stored two-step secret cannot be decrypted") from exc


def new_totp_secret() -> str:
    return pyotp.random_base32()


def provisioning_uri(secret: str, email: str) -> str:
    """The otpauth:// URI the authenticator app scans (or the
    account types in by hand from the secret)."""
    return pyotp.TOTP(secret).provisioning_uri(
        name=email, issuer_name=ISSUER_NAME
    )


def verify_totp_code(secret: str, code: str) -> bool:
    """A TOTP code against a secret. Spaces are ignored (apps and
    users both group digits); valid_window=1 tolerates one 30-second
    step of clock skew either side."""
    code = (code or "").replace(" ", "")
    if not code.isdigit():
        return False
    try:
        return pyotp.TOTP(secret).verify(code, valid_window=1)
    except Exception:
        return False


def new_recovery_codes() -> list[str]:
    """Ten fresh recovery codes, formatted XXXX-XXXX-XXXX."""
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        chars = "".join(
            secrets.choice(_RECOVERY_ALPHABET) for _ in range(_RECOVERY_GROUP * 3)
        )
        codes.append(
            "-".join(
                chars[i : i + _RECOVERY_GROUP]
                for i in range(0, len(chars), _RECOVERY_GROUP)
            )
        )
    return codes


def normalize_recovery_code(code: str) -> str:
    """A recovery code as the account typed it, reduced to its
    canonical form: uppercase, dashes and spaces stripped."""
    return (code or "").upper().replace("-", "").replace(" ", "")


def hash_recovery_code(code: str) -> str:
    """The stored form of a recovery code: SHA-256 of the
    normalized code. Only the hash is stored - a leaked database
    cannot be used to sign in."""
    return hashlib.sha256(normalize_recovery_code(code).encode()).hexdigest()


def recovery_code_matches(code: str, code_hash: str) -> bool:
    return hmac.compare_digest(hash_recovery_code(code), code_hash)


# ---------------------------------------------------------------------------
# Sign-in challenge tokens: issued after the first factor checks out,
# redeemed with the second factor. Cached, short-lived, few attempts.
# ---------------------------------------------------------------------------


def _challenge_key(challenge_token: str) -> str:
    return f"two-step-challenge:{challenge_token}"


def issue_challenge(account_id) -> str:
    """Mint a challenge token for this account. Returns the token;
    the caller hands it to the client, which presents it with the
    second factor."""
    token = secrets.token_urlsafe(32)
    cache.set(
        _challenge_key(token),
        {"account_id": str(account_id), "attempts": 0},
        timeout=settings.TWO_STEP_CHALLENGE_TTL_SECONDS,
    )
    return token


def consume_challenge(challenge_token: str):
    """The account id for a challenge token, or None when the token
    is unknown or expired. A failed second-factor attempt counts
    against the challenge; too many failures invalidate it, so the
    sign-in must start over from the password."""
    if not isinstance(challenge_token, str) or not challenge_token:
        return None
    key = _challenge_key(challenge_token)
    challenge = cache.get(key)
    if not isinstance(challenge, dict):
        return None
    attempts = challenge.get("attempts", 0) + 1
    if attempts > settings.TWO_STEP_MAX_CHALLENGE_ATTEMPTS:
        cache.delete(key)
        return None
    challenge["attempts"] = attempts
    cache.set(key, challenge, timeout=settings.TWO_STEP_CHALLENGE_TTL_SECONDS)
    return challenge.get("account_id")


def invalidate_challenge(challenge_token: str) -> None:
    if isinstance(challenge_token, str) and challenge_token:
        cache.delete(_challenge_key(challenge_token))
