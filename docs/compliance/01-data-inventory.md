# 1. Data collected and where it lives

**Status: Current.** All items below are fields, files, or records
in the code at the commit this pack describes.

## Accounts (senders only)

Signers never have accounts
(`backend/apps/accounts/models.py`, module docstring). Sender
accounts hold (`backend/apps/accounts/models.py`, `Account`):

| Data | Notes |
| --- | --- |
| Email address | Login identifier, unique, lowercased on signup. Also the sender identity for anonymous sends. |
| Name (optional) | Free text, max 120 characters, blank for older accounts. |
| Password hash | Django default hasher (PBKDF2); the plaintext is never stored. See `02-encryption.md`. |
| Tier (`free` / `premium`) and billing status (`active` / `suspended` / `paused` / `expired`) | Billing state, not a credential. |
| Stripe customer id and subscription id | Stored when billing is used; no card data. See `07-subprocessors.md`. |
| Brand name, brand color, brand logo file | Premium display branding; logo stored under `media/branding/`. |
| Two-step state | `two_step_enabled`, Fernet-encrypted TOTP secret, pending secret during setup. See `03-access-controls.md`. |
| Recovery codes | Ten single-use codes per account; only SHA-256 hashes stored. |
| Signing-alert preference | `alerts_enabled`; premium senders can opt out. |
| API keys | `ss_`-prefixed keys; only the 12-character prefix and a SHA-256 hash are stored, plus `last_used_at` and `revoked_at`. Max 10 active keys per account. |
| Staff flags | `is_staff`, `is_superuser` exist on the model but no admin interface is enabled in this tree and no endpoint uses them (see `03-access-controls.md`). |

Terms-change notices are recorded separately
(`TermsNotice`: terms version, effective date, `notified_at`).

## Documents and signing ceremonies

`backend/apps/signing/models.py`:

| Data | Notes |
| --- | --- |
| Document title, original file, original filename | Original file stored under `media/originals/`. Uploads are capped at 25 MB (`backend/apps/signing/views.py`, `MAX_DOCUMENT_BYTES`). |
| Source (`upload` / `url`) and source URL | For URL intake, the URL the server rendered. |
| Signed (sealed) file | Stored under `media/signed/` once the ceremony completes. |
| Sender email and owning account | `owner` is null for free one-off sends; identity is then the sender email. |
| Signer list (draft) | JSON list of name/email pairs, in signing order, stored on the draft before sessions exist. |
| Signing mode (`sequential` / `parallel`) | Sequential is the multi-signer default; parallel lifts order gating. |
| Witness-photo requirement | Sender option, premium senders only; default off. |
| Signing deadline and reminder preference | Deadline defaults at send to the session expiry (30 days); reminders on by default, 7d/3d/1d milestones. |
| Draft token | Unguessable token authorizing anonymous draft edits; returned once at creation, never in list payloads. |
| Status and timestamps | `draft` / `pending` / `signed` / `expired` / `cancelled`; `created_at`, `updated_at`. |

Per signer (`SigningSession`):

| Data | Notes |
| --- | --- |
| Session token | Unguessable token addressing the ceremony (the signing-link credential). |
| Signer name and email | As supplied by the sender; the signer may supply their own email at completion (`signer.email_provided` audit event). |
| Signing order and status | `pending` / `signed` / `expired`; order gates sequential signing. |
| Expiry (`expires_at`) | 30 days after creation by default. |
| `viewed_at`, `expiry_alert_sent_at`, `signed_at` | First view, expiring-soon alert, and signature-submit timestamps. |
| Device evidence | Normalized snapshot at submit: user agent (max 512 chars), platform (max 128), language (max 32), screen width/height, timezone offset in minutes (`_normalize_device_info` in `backend/apps/signing/views.py`). The raw client payload is also kept in the audit event. |
| WebAuthn credential id | Reserved for future passkey-bound sessions; unused in v1, blank. |

Per placed field (`DocumentField`): type (signature, initials,
checkbox, text, date, signed date), page, normalized coordinates
and size, required flag, entered value (`value_text`) or image
file (`media/fields/`), and `completed_at`.

Per reminder (`SigningReminder`): session, milestone (`7d` / `3d` /
`1d`), the address the reminder went to (`sent_to`, snapshotted at
send time), and `sent_at`.

## Evidence and audit records

`backend/apps/signing/models.py`, `AuditEvent`: one row per event
in a session's hash chain - event type, JSON payload, previous
hash, hash, timestamp. Payloads carry SHA-256 digests of the
signature image, witness photo, and field images, not the images
themselves; images are stored as files (see `04-audit-logging.md`
for the full event list).

Signer affirmations: before signing, the signer checks three
boxes - assent to the Terms and Privacy notice, consent to sign
electronically, and confirmation of being 18 or older. The submit
is rejected without all three, and they are recorded in the audit
trail (`signer.consent` event and the `signature.submitted`
payload). The sender likewise represents that each signer is 18
or older before a document can be sent; that representation is
recorded in each `session.created` payload.

Witness photos: stored as `media/sessions/<session-id>/photo.png`
when the signer attaches one. A photo requires the signer to check
an explicit consent box at submit (`photo_consent`); without it the
submit is rejected (`backend/apps/signing/views.py`, submit handler).
The stored copy has EXIF stripped, including GPS
(`backend/apps/signing/trust.py`, `normalize_photo`); the EXIF
capture timestamp is assessed against the server signing time and
the assessment (`full` / `reduced` assurance) is stored in the
audit payload, not the location.

## Webhooks and API use

`backend/apps/webhooks/models.py`:

| Data | Notes |
| --- | --- |
| Endpoint URL, subscribed event types, active flag | Per account; max 10 active endpoints per account. |
| Signing secret | `whsec_`-prefixed; only the 12-character prefix is listed, the ciphertext is Fernet-encrypted at rest, the raw secret is shown once. |
| Delivery log | One row per event per endpoint: event id, event type, payload JSON (document id, title, status, signer statuses - never a signing link, session token, draft token, or secret), status, attempt count, next attempt, last status code, last error, delivered timestamp. |
| Failure counters | `consecutive_failures`, `disabled_at` for auto-disabled endpoints. |

## What is not collected or not stored

- **IP addresses are not stored as database fields.** The client IP
  is used transiently as a cache key for the login-failure counter
  (`backend/apps/accounts/views.py`, `_login_failure_key`) and the
  public verification rate limiter (`backend/apps/signing/verify.py`,
  `_client_ip`); the values live in the cache and expire with it.
- **No card data.** Card details go directly to Stripe; SignSeen
  never sees or stores full card numbers
  (`frontend/app/privacy/page.tsx`).
- **No advertising or cross-site tracking.** The Privacy Policy
  states the service uses only the storage needed to keep the user
  signed in and to run the ceremony
  (`frontend/app/privacy/page.tsx`).
- **No admin audit trail.** Sign-ins, password changes, API-key
  creation/revocation, and two-step changes are written to the
  structured security log, which is not a tamper-evident audit
  trail (see `09-gaps.md`, G5).

## Where it lives

| Store | Contents | Location |
| --- | --- | --- |
| Database | All tables above | Postgres when `DATABASE_URL` is set (all compose stacks: Postgres 16, `docker-compose.yml`); SQLite file `backend/db.sqlite3` is the no-`DATABASE_URL` default for local runs (`backend/config/settings.py`). |
| Media volume | Originals, sealed PDFs, field images, witness photos, brand logos | `MEDIA_ROOT` (`backend/media`); the `media` named volume in the compose stacks, mounted at `/app/media` on the API; files are served by the API after an authorization check, with no public media route. |
| Cache (Redis) | Rate-limit counters, login-failure counters, two-step challenge tokens | Redis service in the compose stacks, `redis://redis:6379/0`; run with `--save '' --appendonly no`, i.e. no persistence (`docker-compose.yml`). Cache contents are reconstructable and expire on their own. |
| Browser | Sender API token in `localStorage`; draft token and post-send confirmation in `sessionStorage` | `frontend/lib/api.ts`. See `03-access-controls.md`. |
| Email | Transactional mail (invites, signed copies, alerts, reminders, password resets) | Sent through the operator's SMTP account when configured; with no SMTP configured the default backend prints mail to the API server log (`backend/config/settings.py`, `EMAIL_BACKEND` default). |
| Backups | Database dump and media archive, when the operator runs them | Operator-held; see `06-backups.md`. |
