# SignSeen compliance evidence pack

A consolidated statement of the security and data-handling controls
in SignSeen, written against the code and the deployment docs - not
against what the product intends to do. Every claim cites the code
or deployment control it describes. Anything not yet built is
labelled **Planned**, never stated as current.

## Version

| Field | Value |
| --- | --- |
| Pack version | 1.1 |
| Pack date | 2026-12-11 |
| Describes | SignSeen at the pre-release state ahead of `v0.1.0-alpha` |
| Frontend package version | 0.1.0 (`frontend/package.json`) |
| License | GPL-3.0 (`LICENSE`) |

Version 1.1 records three further findings from a security review
of the tree (gap register G16-G18) and marks G1, G10, and G15 as
having fixes in review, pending merge. A status of "fix in review,
pending merge" describes work that is not on `main` yet; the gap
statement remains the accurate description of the current tree
until the fix lands.

No release tag exists yet at the time of writing. Re-issue this pack
when `v0.1.0-alpha` is tagged, and again at each release: the version
above must name the release the pack describes, and any control that
changed since must be re-checked against the code.

## Status labels

- **Current** - implemented in the code or deployment docs cited.
- **Planned** - decided or described as future work, not implemented.
  Planned items are listed in `09-gaps.md`, not stated as controls.
- **Gap** - a control a reviewer would expect that does not exist.
  Gaps are listed in `09-gaps.md` with the evidence for the gap.
  Finding a gap creates follow-up work; this pack adds no controls
  (see issue #265 scope: documentation and evidence gathering only).

## Contents

1. `01-data-inventory.md` - data collected and where it lives.
2. `02-encryption.md` - encryption in transit and at rest.
3. `03-access-controls.md` - access controls and authentication.
4. `04-audit-logging.md` - audit logging and verification.
5. `05-retention-deletion.md` - retention and deletion timelines.
6. `06-backups.md` - backup handling, per deployment.
7. `07-subprocessors.md` - subprocessors and integrations.
8. `08-incident-handling.md` - incident handling.
9. `09-gaps.md` - consolidated gap register (planned and missing).

## Scope

- This pack covers the application as shipped in this repository:
  the Django API (`backend/`), the Next.js web app (`frontend/`),
  and the deployment shapes in `docker-compose*.yml`,
  `docs/self-hosting.md`, and the per-cloud deploy docs
  (`docs/aws.md`, `docs/azure.md`, `docs/gcp.md`,
  `docs/digitalocean.md`, `docs/flyio.md`, `docs/railway.md`,
  `docs/vercel.md`).
- The hosted service at `getsignseen.com` runs the production
  compose shape (`docker-compose.prod.yml` on top of
  `docker-compose.yml`); the statements about the hosted service
  are the statements about that shape. A self-hosted install that
  changes the shape (different database, no TLS proxy, no cron
  jobs) does not get the controls that shape provides.
- The user-facing Privacy Policy (`frontend/app/privacy/page.tsx`)
  and Terms (`frontend/app/terms/page.tsx`) describe the hosted
  service in plain language. Where this pack and those pages differ
  in wording, this pack is the technical record; a real difference
  in substance is a bug to fix, not a wording choice.
- Out of scope: legal advice, certification claims, and any
  statement about a deployment the operator runs differently from
  the docs. This pack is evidence for a security review, not a
  SOC 2 report, and SignSeen holds no SOC 2 certification.

## How claims were verified

Each section cites the file that implements the control. The
checks were read from the tree at the commit above, not from
memory: settings (`backend/config/settings.py`), models
(`backend/apps/accounts/models.py`,
`backend/apps/signing/models.py`,
`backend/apps/webhooks/models.py`), auth and crypto
(`backend/apps/accounts/views.py`,
`backend/apps/accounts/two_step.py`,
`backend/apps/accounts/google_auth.py`,
`backend/apps/core/authentication.py`,
`backend/apps/publicapi/authentication.py`,
`backend/apps/publicapi/rate_limit.py`,
`backend/apps/webhooks/crypto.py`,
`backend/apps/webhooks/signing.py`), the audit chain
(`backend/apps/signing/hashing.py`,
`backend/apps/signing/verify.py`,
`backend/apps/signing/pdf.py`), lifecycle commands
(`backend/apps/signing/management/commands/cleanup_expired.py`,
`backend/apps/billing/management/commands/enforce_billing_lifecycle.py`),
and the deployment files (`Caddyfile`,
`docker-compose.yml`, `docker-compose.prod.yml`,
`docker-compose.staging.yml`, `docs/self-hosting.md`).

## Related documents

- `../self-hosting.md` - production deployment, cron jobs, backups,
  security checklist.
- `../staging-deploy.md` - staging deployment.
- `../webhooks.md` - webhook events, payloads, signature checks.
- `../mcp-server.md` - MCP server setup and tools.
- `../two-step-authentication.md` - two-step authentication.
- `../single-sign-on.md` - single sign-on via OpenID Connect.
- `../client-side-verification.md` - client-side verification.
- `../deadlines-and-reminders.md` - signing deadlines and reminders.
- `../openapi.yaml` - versioned public API.
