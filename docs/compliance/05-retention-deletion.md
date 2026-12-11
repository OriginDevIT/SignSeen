# 5. Retention and deletion timelines

**Status: Current.** Timelines below are the coded defaults; the
billing and draft timelines are overridable by environment
variables where noted.

## Timelines

| Item | Timeline | What happens | Evidence |
| --- | --- | --- | --- |
| Signing session | 30 days from creation | Session expires; signatures past expiry are refused (HTTP 410). A sender-set signing deadline can shorten this (deadline defaults at send to the session expiry). | `backend/apps/signing/models.py` (`default_session_expiry`); `backend/apps/signing/views.py` (410 past expiry). |
| Pending document, sessions settled | 30 days from creation | Document marked `expired`; no longer signable. Files are **not** deleted. | `backend/apps/signing/management/commands/cleanup_expired.py`. |
| Draft (never sent) | 30 days from creation | Draft deleted entirely, files included. | `backend/apps/signing/management/commands/cleanup_expired.py`. |
| Signed / completed document, account in good standing | Kept while the account is active, subject to the plan storage limit (100 MB free, 5 GB premium by default). No time-based deletion applies. | No automatic removal. | `backend/apps/signing/limits.py`; `backend/config/settings.py` (`FREE_STORAGE_BYTES`, `PREMIUM_STORAGE_BYTES`); `frontend/app/privacy/page.tsx` (section 5). |
| Premium suspended (payment failed) | 180 days suspended, then expired | Subscription cancelled at Stripe, tier reverts to free, documents still kept. | `backend/apps/billing/management/commands/enforce_billing_lifecycle.py`; `backend/config/settings.py` (`BILLING_SUSPENSION_DAYS`, default 180). |
| Premium expired | 180 more days, then purged | Stored documents purged: original and signed files deleted, document rows deleted; sessions, fields, and audit events go with them through cascade deletes. | `backend/apps/billing/management/commands/enforce_billing_lifecycle.py`; `backend/config/settings.py` (`BILLING_PURGE_DAYS`, default 180). |
| Account deleted by the holder | Immediate | Stripe subscription cancelled first (a failed cancel leaves the account intact instead of stranding a live subscription); then, in one transaction, the account's stored documents and files are deleted and the account row is deleted. | `backend/apps/accounts/views.py` (`me`, DELETE); `_delete_owned_documents`. |
| Password-reset link | The reset email states 24 hours, but the code sets no `PASSWORD_RESET_TIMEOUT`, so Django's default 3-day timeout applies (259200 seconds, Django 5.2 default). The email understates the actual validity; see `09-gaps.md`, G15 (fix in review, pending merge). | Reset URL expires; Django default token generator. | `backend/apps/accounts/views.py` (`password_reset`); `backend/config/settings.py` (no `PASSWORD_RESET_TIMEOUT`). |
| Two-step challenge token | 600 seconds | Cached challenge expires; sign-in must start over from the password. | `backend/config/settings.py` (`TWO_STEP_CHALLENGE_TTL_SECONDS`); `backend/apps/accounts/two_step.py`. |
| Webhook delivery retries | 1 initial attempt + 5 retries over ~7 hours, then failed | Retries at 1m, 5m, 15m, 1h, 6h; endpoint auto-disabled after 5 consecutive failures. Delivery rows remain as the log. | `backend/apps/webhooks/delivery.py`. |
| Terms-change notice | At least 14 days before the change takes effect | Account holders are emailed; the notice is recorded per terms version so a re-run never re-sends. | `backend/apps/accounts/management/commands/send_terms_notice.py`; `backend/apps/accounts/models.py` (`TermsNotice`); `docs/self-hosting.md` (section 4). |

## Deletion semantics - Current

- **Account deletion removes the holder's own documents only.**
  Documents owned by other accounts - including ones where the
  deleting account only signed - are untouched, so a counterparty's
  sealed-document audit chain survives
  (`backend/apps/accounts/views.py`, `_delete_owned_documents`).
  Owner-less documents sent from the account's email are also
  deleted (the same rule that attaches anonymous sends to the
  account at signup).
- **Deleting a document removes its ceremony with it.** Sessions,
  fields, field files, and audit events cascade from the document
  row (`backend/apps/signing/models.py`, `on_delete=CASCADE`).
- **Expiry is not deletion.** An expired pending document keeps
  its files and records until the holder deletes it or the
  billing-lifecycle purge applies. The Privacy Policy states this
  explicitly (`frontend/app/privacy/page.tsx`, section 5).
- **Backups and logs may retain copies briefly after deletion
  from the live service.** The Privacy Policy states this
  (section 5); backup handling is the operator's routine, see
  `06-backups.md`.

## Scheduled jobs that enforce the timelines - Current

The self-hosting guide schedules these from cron on the host
(`docs/self-hosting.md`, section 4):

| Job | Schedule in the guide | Command |
| --- | --- | --- |
| Expire sessions/documents, delete stale drafts | Daily 03:15 | `cleanup_expired` |
| Expiring-soon alerts (premium senders) | Daily 03:30 | `send_expiry_alerts` |
| Signing-deadline reminders | Hourly | `send_signing_reminders` |
| Billing lifecycle (suspend to expire to purge) | Daily 03:45 | `enforce_billing_lifecycle` |
| Webhook retries | Every minute | `process_webhook_retries` |

The timelines above depend on these jobs running. A deployment
that does not schedule them does not expire, purge, or remind on
time. The commands are idempotent and safe to re-run.
