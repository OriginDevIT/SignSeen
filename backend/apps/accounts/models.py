"""Sender accounts (scope §3.10).

Signers never have accounts. Senders get one only for the storage tier:
dashboard, document library, billing. Login is email + password (scope
§3.10); API access uses DRF token auth so the Next.js app can call the API
cross-origin in local dev and same-origin behind the staging proxy.
"""

import hashlib
import hmac
import secrets
import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models


class AccountManager(BaseUserManager):
    def create_user(self, email, password=None, **extra):
        if not email:
            raise ValueError("email is required")
        email = self.normalize_email(email).lower()
        account = self.model(email=email, **extra)
        account.set_password(password)
        account.save(using=self._db)
        return account

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        return self.create_user(email, password, **extra)


class TermsNotice(models.Model):
    """Record of a terms-change notice (issue #210).

    Terms section 10 promises account holders are emailed at least 14
    days before material terms changes take effect. One row per terms
    version; notified_at is stamped when the notice goes out so a
    re-run never re-sends for the same version.
    """

    version = models.CharField(max_length=32, unique=True)
    effective_date = models.DateField()
    notified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"Terms {self.version} (effective {self.effective_date})"


class Account(AbstractBaseUser, PermissionsMixin):
    class Tier(models.TextChoices):
        FREE = "free", "Free"
        PREMIUM = "premium", "Premium"

    class BillingStatus(models.TextChoices):
        ACTIVE = "active", "Active"
        # Payment failed: premium features suspended, documents kept.
        # 180 days suspended -> expired (see enforce_billing_lifecycle).
        SUSPENDED = "suspended", "Suspended (payment failed)"
        # Account holder paused the subscription: features off, data
        # kept, no expiry clock.
        PAUSED = "paused", "Paused"
        # Premium ended: documents kept 180 more days, then purged.
        EXPIRED = "expired", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    # Personal name, collected at signup (optional) and editable on the
    # profile page. Blank for older accounts and anonymous sends; used
    # as the sender's name where the sender appears as a signer.
    # Distinct from brand_name below, which is premium display branding.
    name = models.CharField(max_length=120, blank=True, default="")
    # Control of the email address has been proven (#309): by the
    # verification link, by a password reset link, or by a Google /
    # SSO identity asserting the address. Owner-less documents are
    # claimed only for a verified address, so an account registered
    # with an address the registrant does not control cannot take
    # over that address's documents. Existing accounts start
    # unverified; unverified accounts can sign in and use the
    # product, but claiming and identity linking wait for proof.
    email_verified = models.BooleanField(default=False)
    tier = models.CharField(
        max_length=16, choices=Tier.choices, default=Tier.FREE
    )
    stripe_customer_id = models.CharField(
        max_length=255, blank=True, default=""
    )
    stripe_subscription_id = models.CharField(
        max_length=255, blank=True, default=""
    )
    billing_status = models.CharField(
        max_length=16,
        choices=BillingStatus.choices,
        default=BillingStatus.ACTIVE,
    )
    billing_suspended_at = models.DateTimeField(null=True, blank=True)
    billing_expired_at = models.DateTimeField(null=True, blank=True)
    # Custom branding (premium; scope §3.6). Shown on the signing
    # ceremony, the sealed-PDF certificate page, and transactional
    # emails for documents this account owns. Blank = SignSeen defaults.
    # brand_color is stored as #RRGGBB; the format is enforced by the
    # branding API (a model validator alone does not run on save).
    brand_name = models.CharField(max_length=120, blank=True, default="")
    brand_color = models.CharField(max_length=7, blank=True, default="")
    brand_logo = models.FileField(upload_to="branding/", null=True, blank=True)
    # Two-step authentication (#264): a TOTP authenticator app.
    # totp_secret holds the Fernet-encrypted base32 secret (see
    # apps.accounts.two_step) and is only set once setup is confirmed;
    # totp_pending_secret holds the encrypted secret of a setup in
    # progress, until the account proves it by entering a valid code.
    two_step_enabled = models.BooleanField(default=False)
    totp_secret = models.CharField(max_length=255, blank=True, default="")
    totp_pending_secret = models.CharField(max_length=255, blank=True, default="")
    # Second-factor brute-force and replay state (#365), maintained
    # by apps.accounts.two_step.verify_second_factor: consecutive
    # failed second-factor attempts and when the last one landed
    # (stale failures decay), the lockout deadline once the failure
    # cap is reached, and the last TOTP timestep accepted so a code
    # cannot be replayed inside its validity window. On the account
    # row, not the cache, so the state is shared by every worker and
    # survives restarts and cache eviction.
    two_step_failed_attempts = models.PositiveIntegerField(default=0)
    two_step_last_failed_at = models.DateTimeField(null=True, blank=True)
    two_step_locked_until = models.DateTimeField(null=True, blank=True)
    two_step_last_used_timestep = models.BigIntegerField(null=True, blank=True)
    # Signing alerts (viewed / expiring-soon emails) are a premium
    # feature; accounts can opt out. Default on for premium accounts.
    # Terms and Privacy acknowledgment at signup (#439): the
    # versions the account holder acknowledged and when. Blank /
    # null for accounts created before acknowledgment recording
    # (including operator-created accounts); every self-service
    # signup path stamps them at creation.
    terms_accepted_version = models.CharField(
        max_length=32, blank=True, default=""
    )
    privacy_accepted_version = models.CharField(
        max_length=32, blank=True, default=""
    )
    terms_privacy_accepted_at = models.DateTimeField(null=True, blank=True)
    alerts_enabled = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = AccountManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    @property
    def is_premium(self) -> bool:
        """Premium FEATURES gate: premium tier in good billing standing.

        Suspended (payment failed) and paused accounts keep their tier
        and their documents but lose premium features until they renew
        or resume.
        """
        return (
            self.tier == self.Tier.PREMIUM
            and self.billing_status == self.BillingStatus.ACTIVE
        )

    def __str__(self) -> str:
        return f"{self.email} ({self.tier})"


class ApiKey(models.Model):
    """A versioned public API credential (#260).

    Keys are scoped to one account and authenticate the public API
    (``/api/v1/``) as that account. Only a SHA-256 hash is stored:
    the raw key is shown once, at creation (or rotation), and can
    never be recovered afterwards. ``key_prefix`` identifies the key
    in lists and lookups without exposing it - it is unique so a
    presented key resolves to exactly one row before the hash is
    compared. Revocation is a timestamp, not a delete, so a revoked
    key stays identifiable in lists.
    """

    # Raw keys look like ``ss_<43 url-safe chars>``. The prefix is
    # the first 12 characters (``ss_`` + 9), long enough to identify
    # the key and short enough to show in lists.
    KEY_PREFIX_TEXT = "ss_"
    PREFIX_LENGTH = 12
    MAX_ACTIVE_PER_ACCOUNT = 10

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey(
        Account, related_name="api_keys", on_delete=models.CASCADE
    )
    name = models.CharField(max_length=120)
    key_prefix = models.CharField(max_length=12, unique=True)
    key_hash = models.CharField(max_length=64)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None

    @classmethod
    def _hash(cls, raw_key: str) -> str:
        return hashlib.sha256(raw_key.encode()).hexdigest()

    @classmethod
    def generate(cls, account, name: str):
        """Create a key for this account. Returns (key, raw_key):
        the raw key is returned here and nowhere else - store it
        nowhere, show it once. A prefix collision (vanishingly
        unlikely) retries with a fresh key instead of failing."""
        for _ in range(5):
            raw_key = cls.KEY_PREFIX_TEXT + secrets.token_urlsafe(32)
            prefix = raw_key[: cls.PREFIX_LENGTH]
            if cls.objects.filter(key_prefix=prefix).exists():
                continue
            key = cls.objects.create(
                account=account,
                name=name,
                key_prefix=prefix,
                key_hash=cls._hash(raw_key),
            )
            return key, raw_key
        raise RuntimeError("could not generate a unique API key prefix")

    @classmethod
    def authenticate(cls, raw_key: str):
        """The ApiKey for a presented key, or None. The lookup is by
        prefix first, then a constant-time hash comparison - a wrong
        key, a revoked key, and an unknown prefix all answer the same
        None, so no account detail leaks through the result."""
        if not isinstance(raw_key, str) or not raw_key.startswith(
            cls.KEY_PREFIX_TEXT
        ):
            return None
        prefix = raw_key[: cls.PREFIX_LENGTH]
        try:
            key = cls.objects.select_related("account").get(key_prefix=prefix)
        except cls.DoesNotExist:
            return None
        if key.revoked_at is not None:
            return None
        if not hmac.compare_digest(key.key_hash, cls._hash(raw_key)):
            return None
        if not key.account.is_active:
            return None
        return key

    def __str__(self) -> str:
        return f"API key {self.key_prefix}... for {self.account_id}"


class RecoveryCode(models.Model):
    """A single-use fallback code for two-step authentication (#264).

    Ten are minted when two-step is enabled (and on regeneration).
    Only the SHA-256 hash is stored - the plaintext is shown once,
    at creation, and can never be recovered afterwards. A code is
    spent by stamping used_at; spent codes stay on file so a reuse
    attempt is distinguishable from a never-issued code, but both
    answer the same failure. Disabling two-step deletes all codes.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey(
        Account, related_name="recovery_codes", on_delete=models.CASCADE
    )
    code_hash = models.CharField(max_length=64)
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    @property
    def is_used(self) -> bool:
        return self.used_at is not None

    def __str__(self) -> str:
        return f"Recovery code for {self.account_id} (used: {self.is_used})"


class SsoProvider(models.Model):
    """An organisation's OpenID Connect identity provider (#263).

    Configured by the deployment operator (see the
    ``configure_sso_provider`` management command) - there is no
    self-service setup, so a random account cannot point sign-in
    at its own provider. ``issuer`` is the provider's base URL
    (``https://login.microsoftonline.com/<tenant>/v2.0`` for Entra
    ID, ``https://<domain>.okta.com`` for Okta); discovery reads
    ``<issuer>/.well-known/openid-configuration``. ``domain`` is
    the email domain this provider serves: with ``enforce_sso``
    on, password and Google sign-in for that domain are refused
    and those accounts must come through this provider.
    ``client_secret`` is stored Fernet-encrypted (see
    ``apps.accounts.sso``); a blank secret means a public client.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120)
    issuer = models.URLField(max_length=500, unique=True)
    client_id = models.CharField(max_length=255)
    client_secret_encrypted = models.CharField(
        max_length=500, blank=True, default=""
    )
    domain = models.CharField(max_length=255, blank=True, default="")
    enforce_sso = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        # Normalise once, at the write: issuer without a trailing
        # slash (discovery appends the well-known path), domain
        # lowercased (enforcement compares case-insensitively).
        self.issuer = (self.issuer or "").strip().rstrip("/")
        self.domain = (self.domain or "").strip().lower()
        super().save(*args, **kwargs)

    @property
    def client_secret(self) -> str:
        """The raw client secret, or "" when none is configured.
        Decryption failure is an SsoError - the provider must be
        re-configured, not silently treated as a public client."""
        if not self.client_secret_encrypted:
            return ""
        from .sso import decrypt_client_secret

        return decrypt_client_secret(self.client_secret_encrypted)

    def set_client_secret(self, raw_secret: str) -> None:
        """Store a client secret encrypted. An empty value clears
        it (public client). Does not save - the caller does."""
        if not raw_secret:
            self.client_secret_encrypted = ""
            return
        from .sso import encrypt_client_secret

        self.client_secret_encrypted = encrypt_client_secret(raw_secret)

    def __str__(self) -> str:
        return f"SSO provider {self.name} ({self.issuer})"


class SsoIdentity(models.Model):
    """A link between an account and one identity at one provider
    (#263). The pair (provider, subject) is unique: one provider
    user maps to exactly one account, so two provider users can
    never collide on one account, and a sign-in resolves to the
    same account even if the provider's email claim changes. The
    account itself is keyed by email (see google_auth): a first
    SSO sign-in for an existing password account links to that
    account instead of creating a duplicate."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey(
        Account, related_name="sso_identities", on_delete=models.CASCADE
    )
    provider = models.ForeignKey(
        SsoProvider, related_name="identities", on_delete=models.CASCADE
    )
    subject = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("provider", "subject")]

    def __str__(self) -> str:
        return f"SSO identity {self.subject} at {self.provider_id} for {self.account_id}"
