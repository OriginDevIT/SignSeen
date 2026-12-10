"""Reversible encryption for webhook signing secrets (#261).

A webhook secret differs from an API key: the server must be able
to SIGN with it on every delivery, so a one-way hash is not enough
- the raw secret has to be recoverable server-side. It is stored
Fernet-encrypted (AES-128-CBC + HMAC, via the ``cryptography``
package) under a key derived from the deployment's secret key, so
database access alone does not expose it:

- ``WEBHOOK_ENCRYPTION_KEY`` (env): a Fernet key of its own, when
  a deployment wants webhook secrets under a separate key.
- Otherwise the key is derived from ``SECRET_KEY`` with PBKDF2.

Anyone holding the server key can decrypt the secrets - the same
trust level as Django sessions, which SECRET_KEY already protects.
Rotating the encryption key or SECRET_KEY orphans stored secrets:
existing endpoints keep working only after their secret is rotated
(the management API's rotate endpoint mints a fresh one).
"""

import base64

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

_KDF_SALT = b"signseen-webhook-secret-v1"
_KDF_ITERATIONS = 100_000

_fernet = None


def _encryption_key() -> bytes:
    """A Fernet key (32 url-safe base64 bytes). A deployment-set
    WEBHOOK_ENCRYPTION_KEY wins; otherwise derive one from
    SECRET_KEY so self-hosted installs work with no extra setup."""
    configured = getattr(settings, "WEBHOOK_ENCRYPTION_KEY", "")
    if configured:
        try:
            raw = base64.urlsafe_b64decode(configured.encode())
        except Exception:
            raise ImproperlyConfigured(
                "WEBHOOK_ENCRYPTION_KEY must be a Fernet key "
                "(32 url-safe base64-encoded bytes)"
            )
        if len(raw) != 32:
            raise ImproperlyConfigured(
                "WEBHOOK_ENCRYPTION_KEY must be a Fernet key "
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


def encrypt_secret(raw_secret: str) -> str:
    return _fernet_instance().encrypt(raw_secret.encode()).decode()


def decrypt_secret(ciphertext: str) -> str:
    """The raw secret for a stored ciphertext. Raises ValueError
    when the ciphertext cannot be decrypted under the current key
    (the encryption key changed - rotate the endpoint's secret)."""
    try:
        return _fernet_instance().decrypt(ciphertext.encode()).decode()
    except (InvalidToken, ValueError, TypeError) as exc:
        raise ValueError(
            "webhook secret cannot be decrypted with the current "
            "encryption key - rotate the endpoint secret"
        ) from exc
