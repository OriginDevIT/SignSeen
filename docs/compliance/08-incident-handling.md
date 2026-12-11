# 8. Incident handling

**Status: Planned / Gap.** There is no documented incident
response plan, no security-contact channel, and no breach
notification procedure in this repository. This section states
what exists today, so a reviewer can see the gap plainly instead
of reading a plan that does not exist.

## What exists today - Current

| Capability | What it does | Evidence |
| --- | --- | --- |
| Tamper detection on the audit trail | `verify_chain` recomputes every link in a session's hash chain; the server verify endpoints and the client-side verification flow expose the check. A tampered audit record is detectable, not silently accepted. | `backend/apps/signing/hashing.py`; `backend/apps/signing/verify.py`; `docs/client-side-verification.md`. |
| Sealed-document verification | Anyone with the sealed PDF can check its hash and certificate against the audit seal; the verify endpoints are rate-limited per IP. | `backend/apps/signing/verify.py`; `backend/apps/signing/pdf.py`. |
| Credential revocation | Logout deletes the sender token server-side; password reset deletes all of the account's tokens; API keys can be revoked or rotated (revocation is a timestamp, so a revoked key stays identifiable); webhook secrets can be rotated; webhook endpoints can be deactivated or deleted. | `backend/apps/accounts/views.py` (`logout`, `password_reset_confirm`, `api_key_revoke`, `api_key_rotate`); `backend/apps/webhooks/views.py`. |
| Endpoint auto-disable | A webhook endpoint whose deliveries keep failing is auto-disabled after 5 consecutive failures, stopping repeated delivery attempts to a dead or hostile receiver. | `backend/apps/webhooks/delivery.py`; `backend/apps/webhooks/models.py`. |
| Account closure | The holder can delete their account, which cancels the Stripe subscription and deletes their stored documents and files (see `05-retention-deletion.md`). | `backend/apps/accounts/views.py` (`me`, DELETE). |
| Abuse throttling | Login failures, public verification, and API keys are rate-limited (see `03-access-controls.md`), which bounds credential-stuffing and enumeration attempts. | `backend/config/settings.py`; `backend/apps/accounts/views.py`; `backend/apps/signing/verify.py`; `backend/apps/publicapi/rate_limit.py`. |
| Stripe webhook verification | Billing webhooks are signature-verified, so a forged payment event cannot change billing state. | `backend/apps/billing/views.py` (`webhook`). |
| Terms-change notice | Material terms changes are emailed at least 14 days before they take effect, with the notice recorded per version. | `backend/apps/accounts/management/commands/send_terms_notice.py`. |

## What does not exist - Gap

- **No incident response plan.** No document names who responds,
  what the steps are, or what the timeframes are. No severity
  classification, no containment or eradication steps, no
  post-incident review.
- **No security-contact channel on `main` yet.** A `SECURITY.md`
  naming a disclosure contact, supported versions, and reporting
  scope is in review, pending merge. Until it lands there is no
  published address or procedure for reporting a vulnerability.
- **No breach notification procedure.** Nothing in the code or
  docs describes how affected senders or signers are notified, or
  within what timeframe, if personal data is exposed.
- **No security monitoring or alerting.** There is no structured
  application logging (`LOGGING` is not set in
  `backend/config/settings.py`), no login-failure alerting to the
  account holder, and no alerting on audit-chain verification
  failures. Detection depends on someone running the verify
  endpoints or noticing an operational symptom.
- **No backup-integrity or restore testing schedule.** Backups
  are a manual operator routine with no required test cadence
  (see `06-backups.md`).
- **No data-breach record-keeping.** The audit trail records
  signing ceremonies; it does not record incidents or responses.

## Planned

The security-contact channel is in review, pending merge (see
above). A written incident response plan and a breach
notification procedure remain **Planned**, not current, and the
disclosure channel alone does not close G1. Until they exist, the
honest statement for a security review is: detection is limited
to the tamper-evident audit trail and the revocation controls
above; response is ad hoc. See `09-gaps.md`, G1.
