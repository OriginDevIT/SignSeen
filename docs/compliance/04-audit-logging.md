# 4. Audit logging

**Status: Current**, for the signing ceremony. Account and system
activity is not audit-logged; see the gaps at the end.

## The hash-chained audit trail - Current

Every signing session carries its own tamper-evident audit trail
(`backend/apps/signing/models.py`, `AuditEvent`;
`backend/apps/signing/hashing.py`):

- Each event's SHA-256 hash covers the previous event's hash, the
  server timestamp, the event type, and the canonical JSON payload
  (keys sorted, compact separators). The first event chains from a
  genesis hash of 64 zeroes.
- `verify_chain` recomputes every link; a single altered byte
  anywhere breaks the chain.
- The sealed PDF's certificate page prints the hash of the
  `document.sealed` event (the audit seal), and the seal must match
  the hash of that event in the trail
  (`backend/apps/signing/pdf.py`, `seal_document`).
- Verification is exposed two ways: the server-side verify
  endpoints (`backend/apps/signing/verify.py`, including hash
  verification of a document's bytes) and the client-side
  verification flow documented in
  `docs/client-side-verification.md` (the client checks the sealed
  file's hash and certificate locally; the audit chain itself is
  not recomputed locally, and the doc states why).
- Images are stored as files; the payload carries their SHA-256
  digests, so a swapped image is detectable from the trail.

## Audit event types - Current

Recorded with `record_event` in `backend/apps/signing/views.py`
(and `backend/apps/signing/pdf.py` for the seal):

| Event | When it is recorded |
| --- | --- |
| `session.created` | A signing session is created at send time (one per signer). Payload includes `sender_age_representation`: the sender represented that each signer is 18 or older, which the send requires. |
| `signer.email_provided` | A signer supplies their own email at completion. |
| `signing.viewed` | A signer opens a live pending session for the first time (`viewed_at` is stamped; the first view also fires the `document.viewed` webhook event). |
| `signer.consent` | A signer submits, immediately before `signature.submitted`. Payload: `terms_privacy_assent`, `electronic_signing_consent`, and `age_18_confirmation`, each true - the server rejects a submission without all three. Photo consent is separate and stays on `signature.submitted`. |
| `signature.submitted` | A signer submits their signature. Payload: signature SHA-256 and file, photo SHA-256 and file (when a photo was attached), `photo_consent`, the three signer affirmations above, the photo EXIF assessment (`photo_assurance`: `full` / `reduced` with reason), the raw device info, and the signer email. |
| `field.completed` | One event per completed field: field id, type, page, session, signer name, and the value (or the value's SHA-256 and file for image values). |
| `document.sealed` | The last signer signs and the document seals. Payload carries the sealed file's hash only in the follow-up `sealed_file.recorded` event (the sealed event's hash is printed on the certificate before the file exists, so the file hash cannot be inside it). |
| `sealed_file.recorded` | Recorded right after sealing, carrying the sealed file's hash. |
| `session.declined` | The declining session is marked declined (the signer declined to sign). |

Note: `document.sent`, `document.signed`, `document.completed`,
and `document.declined` look like audit event names but are
webhook events only - they are emitted with `emit_event`, never
recorded with `record_event`, and do not appear in the hash chain
(`backend/apps/signing/views.py`). The webhook event catalog is
listed under "Webhook delivery log" below.

## What the audit trail does not cover - Current (as gaps)

- **Login and account events go to the security log, not the
  audit chain.** Sign-ins, password changes, API-key
  creation/revocation/rotation, and two-step changes are written
  as structured security events (`backend/apps/core/security_log.py`),
  but that log is plain application logging: no hash chain, no
  retention, no alerting (see `09-gaps.md`, G5).
- **Reminders write no audit events.** `SigningReminder` rows are
  the reminder record; the audit chain covers the ceremony itself
  (`backend/apps/signing/models.py`, `SigningReminder` docstring).
- **Expiry writes no audit events.** `cleanup_expired` marks
  sessions and documents expired without recording audit events;
  expiry is operational, not ceremonial. Expired sessions and
  documents do emit a `document.expired` webhook event
  (`backend/apps/signing/management/commands/cleanup_expired.py`).
- **The chain is per session, not per document or per account.**
  There is no cross-session or account-level chain.
- **Security events are structured; log routing is not
  configured.** Security events are emitted as structured log
  records, but there is no `LOGGING` setting in
  `backend/config/settings.py` configuring routing or retention,
  and nothing alerts on them. See `09-gaps.md`, G2.

## Webhook delivery log - Current

Separate from the audit trail: one `WebhookDelivery` row per event
per subscribed endpoint, recording status, attempt count, next
attempt, last status code, last error, and delivered timestamp
(`backend/apps/webhooks/models.py`). Retries run on backoff
(1 minute, 5 minutes, 15 minutes, 1 hour, 6 hours; 1 initial
attempt + 5 retries, max 6 attempts); an endpoint is auto-disabled
after 5 consecutive failed attempts in a row
(`backend/apps/webhooks/delivery.py`). Webhook event types are
`document.sent`, `document.viewed`, `document.signed`,
`document.completed`, `document.declined`, `document.expired`
(`backend/apps/webhooks/events.py`). A document cancelled by its
sender emits no webhook event (`docs/webhooks.md`).

## Witness-photo evidence - Current

The witness photo is assessed, not just stored
(`backend/apps/signing/trust.py`, `assess_photo`): the photo's
EXIF capture timestamp is compared with the server signing
timestamp (5-minute tolerance). A match records `full` assurance;
a mismatch, a missing or unparseable timestamp, or an unreadable
photo records `reduced` assurance with a reason. The assessment is
a heuristic and is documented as such everywhere it surfaces:
EXIF is client-controlled and trivially rewritten, so it never
blocks signing. The stored copy has EXIF stripped, including GPS
(`normalize_photo`).
