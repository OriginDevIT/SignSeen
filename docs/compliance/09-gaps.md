# 9. Gap register

Consolidated list of the controls a reviewer would expect that
this pack found missing or planned. Each gap cites the evidence
for it. Gaps found become separate issues (issue #265 scope:
documentation only, no new controls in that issue). Nothing here
is a control; do not cite this file as evidence that a control
exists.

| ID | Gap | Status | Evidence |
| --- | --- | --- | --- |
| G1 | No incident response plan, security-contact channel, or breach notification procedure. | Planned | No plan, `SECURITY.md`, or security contact exists in the tree; see `08-incident-handling.md`. |
| G2 | No structured application logging or security alerting. No `LOGGING` setting; operational errors surface through the console only. No alerting on failed sign-ins or audit-chain failures. | Gap | `backend/config/settings.py` (no `LOGGING`); `backend/apps/accounts/views.py` (`login` logs nothing on failure). |
| G3 | No encryption at rest provided by the application for the database or media files. At-rest encryption depends on host/cloud disk encryption, and only the AWS deploy doc states encrypted storage. | Gap (deployment-dependent) | `02-encryption.md`; `docs/aws.md` (RDS and EFS stated encrypted); other deploy docs state none. |
| G4 | Session and draft tokens are stored in the database as issued, so a database read exposes live signing links and draft credentials. API keys and recovery codes are hashed; tokens are not. | Gap | `backend/apps/signing/models.py` (`token`, `draft_token` stored as issued); contrast `ApiKey.key_hash`, `RecoveryCode.code_hash` in `backend/apps/accounts/models.py`. |
| G5 | No login or account-change audit trail. Sign-ins, password changes, API-key creation/revocation/rotation, and two-step changes are not written to any log. The hash-chained trail covers the signing ceremony only. | Gap | `backend/apps/signing/hashing.py` (per-session chain); no audit writes in `backend/apps/accounts/views.py`. |
| G6 | No automated backup in the application. Backups are a manual operator routine with no enforced schedule, no backup retention period, and no backup encryption set by the repo. Fly.io and Vercel deploy docs state no backup provision; the DigitalOcean dev database has none. | Gap | `06-backups.md`; `docs/self-hosting.md` (section 5); `docs/digitalocean.md`; `docs/flyio.md`. |
| G7 | Development defaults are insecure if ever used in production: settings default `SECRET_KEY` is `"dev-only-insecure-key"` and the base compose stack sets `DJANGO_DEBUG=1` with `dev-only-secret-key-change-me`. With `DEBUG` off the app refuses to start on a development, placeholder, or short secret, or on a wildcard host list, so the defaults cannot serve production silently; a deployment that leaves `DEBUG` on in production is still exposed. | Mitigated (fail-closed when `DEBUG` is off) | `backend/config/settings.py`; `docker-compose.yml`; `docker-compose.prod.yml`. |
| G8 | Rotating the Fernet encryption key or `SECRET_KEY` orphans stored TOTP secrets and webhook signing secrets; there is no re-encryption tool, and recovery is manual (re-run two-step setup, rotate webhook secrets). | Gap (documented behavior) | `backend/apps/accounts/two_step.py`; `backend/apps/webhooks/crypto.py`. |
| G9 | No data-processing agreement (DPA) text or subprocessor contract record in the repository. DPA coverage for Stripe, Google, GoHighLevel, and cloud hosts is a matter for the operator's contracts. | Gap | `07-subprocessors.md`. |
| G10 | Media files are served directly by Caddy with no authorization check (`/media/*` is a plain file server). Protection rests on path unpredictability (UUIDs in file paths), not on an access check. | Gap | `Caddyfile` (`handle_path /media/*`); `docker-compose.prod.yml` (media mounted read-only at `/srv/media`). |
| G11 | Passkey-bound sessions are not implemented. The session model reserves `webauthn_credential_id` for future WebAuthn use; it is unused in v1. | Planned | `backend/apps/signing/models.py` (`webauthn_credential_id`, "Reserved for future passkey-bound sessions (WebAuthn). Unused in v1."). |
| G12 | The Privacy Policy states data is "encrypted in transit (TLS) and at rest on our hosting infrastructure." For the hosted service that is the host's claim; for a self-hosted install, at-rest encryption is whatever the operator's disk provides (see G3). The policy wording does not distinguish the two. | Note (wording, not code) | `frontend/app/privacy/page.tsx` (section 4); `02-encryption.md`. |
| G13 | The audit chain is per session only. There is no cross-session or account-level chain, and reminders and expiry leave no audit events. | Gap (by design, stated in code) | `backend/apps/signing/models.py` (`SigningReminder` docstring); `backend/apps/signing/management/commands/cleanup_expired.py` ("Expiry is operational, not ceremonial, so no audit events are recorded"). |
| G14 | No restore test has been performed as part of this pack, and no restore-test cadence is set. An untested backup is not a backup. | Gap | `06-backups.md`. |
| G15 | Password-reset email states the link is valid 24 hours, but no `PASSWORD_RESET_TIMEOUT` is set, so Django's default 3-day timeout applies. The email understates the actual validity window. | Gap (wording vs. behavior) | `backend/apps/accounts/views.py` (`password_reset` email text); `backend/config/settings.py` (no `PASSWORD_RESET_TIMEOUT`); Django 5.2 default is 259200 seconds. |

## Resolved by this pack

None. This pack documents controls and gaps; it changes no
control. Each gap above should be triaged into its own follow-up
issue.
