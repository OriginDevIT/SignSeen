# 2. Encryption in transit and at rest

**Status: Current**, except where a statement is marked as
deployment-dependent or as a gap.

## In transit - Current

| Control | Evidence |
| --- | --- |
| HTTPS on every public surface in the compose deployments | Caddy terminates TLS with automatic Let's Encrypt certificates (`Caddyfile`; `docker-compose.prod.yml`, `docker-compose.staging.yml`). The base dev compose stack is HTTP-only and must never be exposed as-is (`docs/self-hosting.md`). |
| HSTS, 1 year | `DJANGO_HSTS_SECONDS: "31536000"` in the production overlay (`docker-compose.prod.yml`); `SECURE_HSTS_INCLUDE_SUBDOMAINS` follows when HSTS is on (`backend/config/settings.py`). |
| Secure cookies outside debug mode | `SESSION_COOKIE_SECURE` and `CSRF_COOKIE_SECURE` default on when `DEBUG` is off (`backend/config/settings.py`). |
| Correct scheme behind the TLS proxy | `DJANGO_BEHIND_TLS_PROXY=1` sets `SECURE_PROXY_SSL_HEADER` so Django trusts `X-Forwarded-Proto` from Caddy (`backend/config/settings.py`, production overlay). |
| SMTP uses TLS by default | `EMAIL_USE_TLS` defaults to `1` (`backend/config/settings.py`). |
| Webhook deliveries go to HTTPS only | Endpoint URLs must be `https`, except `http` to a loopback host for local development; URLs carrying credentials are rejected (`docs/webhooks.md`). Delivery is also SSRF-guarded: endpoint URLs must resolve only to public addresses at registration and at delivery, and redirects are refused (gap G17 in `09-gaps.md`, closed; DNS-rebinding residual documented there). |
| Stripe and Google traffic is TLS | Stripe API calls go through the `stripe` library and Google ID-token verification through `google-auth`, both over HTTPS (`backend/apps/billing/views.py`, `backend/apps/accounts/google_auth.py`). |
| Framing denied | `X-Frame-Options: DENY` (`backend/config/settings.py`). |

## At rest - Current, with deployment-dependent parts

The application itself does **not** encrypt the database or the
media files. At-rest encryption for stored documents, photos, and
database rows comes from the host or cloud storage layer, and only
one deploy doc states it explicitly:

| Layer | State |
| --- | --- |
| AWS deploy | Postgres on RDS, stated encrypted, and the EFS media filesystem, stated encrypted (`docs/aws.md`). |
| GCP, Azure, DigitalOcean, Railway, Fly.io, Vercel deploy docs | No at-rest encryption statement for the database or media volume in those docs. Do not assume it; confirm with the provider. |
| Self-hosted (compose) | No disk encryption is configured by the repo. The operator's host disk encryption, if any, is the only layer (`docs/self-hosting.md` does not claim one). |

Field-level protections the application does provide:

| Data | Protection | Evidence |
| --- | --- | --- |
| Passwords | Django default hasher, PBKDF2 (`django.contrib.auth.hashers.PBKDF2PasswordHasher` is first in Django 5.2's default `PASSWORD_HASHERS`; no custom `PASSWORD_HASHERS` setting exists in this tree). Django 5.2.18 (`backend/requirements.txt`). | `backend/config/settings.py` (no override); `backend/apps/accounts/models.py` (`Account` uses `set_password`). |
| API keys | Only a SHA-256 hash is stored; the raw key is shown once at creation or rotation and can never be recovered afterwards. Lookup is by prefix, then a constant-time hash comparison. | `backend/apps/accounts/models.py`, `ApiKey`. |
| Two-step recovery codes | Only SHA-256 hashes stored; plaintext shown once at creation. | `backend/apps/accounts/models.py`, `RecoveryCode`; `backend/apps/accounts/two_step.py`. |
| TOTP secrets | Fernet-encrypted (AES-128-CBC + HMAC, via `cryptography`). Key is `TWO_STEP_ENCRYPTION_KEY` when set, else PBKDF2-HMAC-SHA256 derived from `SECRET_KEY` (100,000 iterations, fixed salt `signseen-two-step-secret-v1`). Database access alone does not expose the secret. | `backend/apps/accounts/two_step.py`. |
| Webhook signing secrets | Fernet-encrypted under `WEBHOOK_ENCRYPTION_KEY` when set, else PBKDF2 derived from `SECRET_KEY` (100,000 iterations, salt `signseen-webhook-secret-v1`). The server must be able to sign with the secret, so a one-way hash is not possible here. | `backend/apps/webhooks/crypto.py`, `backend/apps/webhooks/models.py`. |
| Audit chain | SHA-256 hash chain (see `04-audit-logging.md`). This is tamper evidence, not encryption. | `backend/apps/signing/hashing.py`. |
| Sealed PDFs and photos | File contents are not encrypted by the application; see the storage-layer rows above. Photo SHA-256 digests are recorded in the audit payload. | `backend/apps/signing/models.py`; `backend/apps/signing/views.py` (submit handler). |

## Secrets and keys - Current, with a known limitation

- Production requires `DJANGO_SECRET_KEY` to be set in the
  environment file (`docker-compose.prod.yml` uses
  `${DJANGO_SECRET_KEY:?set DJANGO_SECRET_KEY in .env.prod}`).
- The settings default (`"dev-only-insecure-key"`) and the base
  compose value (`dev-only-secret-key-change-me`) are development
  placeholders; the self-hosting guide instructs generating a
  random secret (`docs/self-hosting.md`). With `DEBUG` off the app
  refuses to start on a development, placeholder, or short secret,
  so a production deployment cannot run on a default secret
  silently (see `09-gaps.md`, G7).
- Anyone holding `SECRET_KEY` (or the dedicated Fernet keys) can
  decrypt stored TOTP and webhook secrets; the code states this
  trust level explicitly (`backend/apps/webhooks/crypto.py`).
  Rotating the encryption key or `SECRET_KEY` orphans stored
  secrets: existing TOTP setups must be re-run and webhook secrets
  rotated (see `09-gaps.md`, G8). There is no re-encryption tool.
- Session and draft tokens are random 32-byte URL-safe tokens
  (`secrets.token_urlsafe(32)`, `backend/apps/signing/models.py`)
  stored in the database as issued, so a database read exposes
  them (see `09-gaps.md`, G4). API keys and recovery codes are the
  exception: hashed, never recoverable.

## Not a control (do not cite as one)

- The Redis cache holds no persistent data and no encryption is
  configured for it; it holds only counters and short-lived
  challenge tokens (`docker-compose.yml`).
- The default email backend prints mail to the server log, which
  means unsigned mail content (including signing links and
  password-reset links) lands in logs on a deployment without SMTP
  configured (`backend/config/settings.py`).
