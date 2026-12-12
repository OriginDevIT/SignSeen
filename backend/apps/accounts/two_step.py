"""Two-step authentication (TOTP + recovery codes) (#264).

An account enables a second factor - a TOTP authenticator app - and
must then present it at every sign-in (password, Google, or SSO).
The TOTP secret is stored Fernet-encrypted under a key derived from
the deployment's secret key, following the webhook-signing-secret
pattern in ``apps.webhooks.crypto``: database access alone does not
expose it. Recovery codes are the fallback for a lost authenticator:
ten single-use codes, stored as SHA-256 hashes (the plaintext is
shown once, at creation), usable at sign-in and to disable two-step.

Sign-in with two-step enabled is a two-call flow: the first call
(password, Google, or SSO) verifies the first factor and returns a
short-lived, single-use challenge token; the second call presents
the TOTP code (or a recovery code) with that token and receives the
session token. Challenge tokens live in the cache, not the database,
and allow only a few attempts before they are invalidated.

The per-challenge attempt limit alone does not bound guessing: a
correct first factor mints a fresh challenge, so attempts could loop
across challenges indefinitely (#365). The bound that holds is
per-account state in the database (fields on the account): a
second-factor failure counter with a lockout window, independent of
challenge tokens and of which first factor was used, plus the last
TOTP timestep accepted, so a code cannot be replayed inside its
validity window. The database is deliberate over the cache here:
the cache is per-process unless REDIS_URL is set, and a restart or
eviction would clear a cached lockout or replay record, while the
account row is shared by every worker and survives restarts.
"""

import base64
import hashlib
import hmac
import secrets
import time
from datetime import timedelta
from enum import Enum

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.utils import timezone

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


def matched_totp_timestep(secret: str, code: str, at_time=None):
    """The TOTP timestep a code matches, or None when it matches no
    timestep in the accepted window. Spaces are ignored (apps and
    users both group digits); the window tolerates one 30-second
    step of clock skew either side, like valid_window=1. Returning
    the timestep (not just a boolean) is what lets the caller
    refuse a code whose timestep was already accepted (#365). When
    a code happens to match two timesteps, the later one wins - it
    is a valid code for that timestep too."""
    if not isinstance(code, str):
        return None
    code = code.replace(" ", "")
    if not code.isdigit():
        return None
    try:
        totp = pyotp.TOTP(secret)
        counter = int(at_time if at_time is not None else time.time()) // totp.interval
        matched = None
        for offset in (-1, 0, 1):
            candidate = counter + offset
            if hmac.compare_digest(totp.generate_otp(candidate), code):
                matched = candidate
        return matched
    except Exception:
        return None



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
    if not isinstance(code, str):
        return ""
    return code.upper().replace("-", "").replace(" ", "")


def hash_recovery_code(code: str) -> str:
    """The stored form of a recovery code: SHA-256 of the
    normalized code. Only the hash is stored - a leaked database
    cannot be used to sign in."""
    return hashlib.sha256(normalize_recovery_code(code).encode()).hexdigest()


def recovery_code_matches(code: str, code_hash: str) -> bool:
    return hmac.compare_digest(hash_recovery_code(code), code_hash)


# ---------------------------------------------------------------------------
# Per-account second-factor failure counter, lockout, and TOTP replay
# tracking (#365). State lives on the account row (see the module
# docstring for why the database, not the cache). Every path that
# verifies the second factor - sign-in redemption for password,
# Google, and SSO challenges alike, disabling two-step, and minting
# fresh recovery codes - goes through verify_second_factor, so the
# counter gates all of them. First-factor success never touches this
# state; only a successful second factor (or the lockout window
# lapsing) clears it.
# ---------------------------------------------------------------------------


class SecondFactorResult(Enum):
    OK = "ok"
    INVALID = "invalid"
    LOCKED = "locked"


# The account fields this module maintains, synced back onto the
# caller's instance after verification under the row lock.
_STATE_FIELDS = (
    "two_step_failed_attempts",
    "two_step_last_failed_at",
    "two_step_locked_until",
    "two_step_last_used_timestep",
)


def _max_failed_attempts() -> int:
    return max(1, settings.TWO_STEP_MAX_FAILED_ATTEMPTS)


def _lockout_seconds() -> int:
    return max(0, settings.TWO_STEP_LOCKOUT_SECONDS)


def second_factor_locked(account, now=None) -> bool:
    """True while the account's second-factor lockout is in force.
    Checked before a challenge is issued (every first-factor path)
    and again before a presented code is verified, so a challenge
    minted before the lockout engaged cannot redeem during it."""
    locked_until = account.two_step_locked_until
    return locked_until is not None and locked_until > (now or timezone.now())


def _clear_failure_state(account) -> None:
    account.two_step_failed_attempts = 0
    account.two_step_last_failed_at = None
    account.two_step_locked_until = None


def _decay_stale_failures(account, now) -> None:
    """Reset the counter when it no longer describes a current
    guessing run: the lockout window has lapsed, or the last failure
    is older than the lockout window, so isolated typos spread over
    days never accumulate into a lockout. In-memory only - the
    caller saves the account on both the success and failure paths,
    which persists the reset either way."""
    if account.two_step_locked_until is not None:
        if account.two_step_locked_until <= now:
            _clear_failure_state(account)
        return
    last_failed = account.two_step_last_failed_at
    if last_failed is not None and now - last_failed > timedelta(
        seconds=_lockout_seconds()
    ):
        _clear_failure_state(account)


def _record_failure(account, now) -> SecondFactorResult:
    _decay_stale_failures(account, now)
    account.two_step_failed_attempts += 1
    account.two_step_last_failed_at = now
    if account.two_step_failed_attempts >= _max_failed_attempts():
        account.two_step_locked_until = now + timedelta(
            seconds=_lockout_seconds()
        )
    account.save(update_fields=list(_STATE_FIELDS))
    return SecondFactorResult.INVALID


def _record_success(account, timestep=None) -> SecondFactorResult:
    _clear_failure_state(account)
    if timestep is not None:
        account.two_step_last_used_timestep = timestep
    account.save(update_fields=list(_STATE_FIELDS))
    return SecondFactorResult.OK


def verify_second_factor(account, code="", recovery_code=""):
    """Verify a presented second factor against the account's stored
    secret or recovery codes, maintaining the failure counter,
    lockout, and TOTP replay record (#365).

    Returns a SecondFactorResult: OK, INVALID (wrong, replayed, or
    spent code - the failure counts toward the lockout), or LOCKED
    (the lockout is in force - the code is not checked, a recovery
    code is not spent, and the attempt counts nothing further).

    The account row is re-read under select_for_update inside a
    transaction, so concurrent attempts against one account
    serialise: the counter cannot be raced past its cap, one TOTP
    timestep cannot be accepted twice, and one recovery code cannot
    be spent twice. The maintained fields are synced back onto the
    caller's instance.

    A stored secret that no longer decrypts (the encryption key
    changed) fails closed as INVALID - the recovery codes still
    work, so the account is never locked out by a key rotation.
    """
    from .models import Account

    now = timezone.now()
    with transaction.atomic():
        try:
            locked = Account.objects.select_for_update().get(pk=account.pk)
        except Account.DoesNotExist:
            return SecondFactorResult.INVALID
        try:
            if not locked.two_step_enabled:
                return SecondFactorResult.INVALID
            if second_factor_locked(locked, now):
                return SecondFactorResult.LOCKED
            _decay_stale_failures(locked, now)
            if code:
                if not locked.totp_secret:
                    return _record_failure(locked, now)
                try:
                    secret = decrypt_totp_secret(locked.totp_secret)
                except ValueError:
                    return _record_failure(locked, now)
                timestep = matched_totp_timestep(secret, code)
                if timestep is None:
                    return _record_failure(locked, now)
                last_used = locked.two_step_last_used_timestep
                if last_used is not None and timestep <= last_used:
                    # Replay: this timestep (or a later one) was
                    # already accepted. Counts as a failure, so
                    # replay probing also runs into the lockout.
                    return _record_failure(locked, now)
                return _record_success(locked, timestep=timestep)
            if recovery_code:
                for stored in locked.recovery_codes.filter(
                    used_at__isnull=True
                ):
                    if recovery_code_matches(recovery_code, stored.code_hash):
                        # Spend atomically: only the attempt that
                        # stamps used_at on a still-unused row wins.
                        spent = locked.recovery_codes.filter(
                            pk=stored.pk, used_at__isnull=True
                        ).update(used_at=now)
                        if spent:
                            return _record_success(locked)
                        return _record_failure(locked, now)
                return _record_failure(locked, now)
            return _record_failure(locked, now)
        finally:
            for field in _STATE_FIELDS:
                setattr(account, field, getattr(locked, field))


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
