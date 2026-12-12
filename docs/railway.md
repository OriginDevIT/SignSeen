# Deploy the full stack to Railway

Railway hosts the whole stack in one project: the Django API, the
Next.js web app, Postgres, Redis, a media volume, and the five daily
lifecycle jobs as cron services. The configuration lives in
`.railway/railway.ts` (Railway Infrastructure as Code) - it is the
single source for the project, applied with the Railway CLI.

This is the full-stack counterpart to
[docs/vercel.md](vercel.md), which hosts the web app only and needs
an already-running API. On Railway there is no separate API host to
provision first: the template (or the CLI apply) creates the API, the
database, the cache, and the storage together.

## 0. What gets provisioned

| Resource | What it is | Where it lives |
|---|---|---|
| `api` | Django API behind gunicorn (2 workers). Migrations run as a pre-deploy command, so a failed migration stops the deploy. Healthcheck: `/api/health/`. | Railway service, `backend/` |
| `web` | Next.js web app, production build. Healthcheck: `/`. | Railway service, `frontend/` |
| `postgres` | Railway-managed Postgres. The API reads it as `DATABASE_URL`; the frontend never talks to it. | Railway database |
| `redis` | Railway-managed Redis. Shared cache for the verify rate limiter and the login-failure counter; without it the API falls back to a per-process cache. | Railway database |
| `media` | 5 GB persistent volume, mounted at `/app/media` on `api` (MEDIA_ROOT), with weekly backups. Uploaded documents, evidence photos, and sealed PDFs live here. Free accounts are capped at 100 MB total storage, premium at 5 GB (enforced by the API). Documents are capped at 25 MB each. | Railway volume |
| Cron services | `cleanup-expired`, `send-expiry-alerts`, `send-signing-reminders`, `enforce-billing-lifecycle`, `process-webhook-retries` - the same five jobs as [docs/self-hosting.md](self-hosting.md) section 4, on the same schedules. | Railway cron services |

External services Railway does NOT provide - provision these
first, or accept the stated fallback:

| Dependency | What to provision | If you skip it |
|---|---|---|
| Mail | An SMTP account (`EMAIL_HOST` and friends). Railway has no bundled SMTP. | Mail is only logged to the API console and **signers receive no copies** (signed-copy delivery and password resets do not go out). |
| Stripe | Optional. A secret key, a publishable key, one Price ID per plan (monthly/annual), and a webhook signing secret. Register the webhook endpoint `https://<api-domain>/api/billing/webhook/` in the Stripe dashboard. | Billing endpoints answer 503 and the app runs free-tier only. |
| Google sign-in | Optional. One OAuth client ID, set as both `GOOGLE_OAUTH_CLIENT_ID` (API) and `NEXT_PUBLIC_GOOGLE_CLIENT_ID` (web). | Password-only sign-in; with no client ID the Google button is not offered. |
| Support chat | Optional. A GoHighLevel widget ID (`NEXT_PUBLIC_GHL_CHAT_WIDGET_ID`). | No chat widget. |

## 1. One-click deploy (template)

The Deploy button needs a published Railway template, and a
template is created from a project in the Railway dashboard - it
cannot be minted from the repo alone. The owner steps, done once:

1. Deploy the project once by the CLI path in section 2 and confirm
   it works (Railway's publish terms require the template to be
   tested from scratch and working without manual fixes).
2. In the Railway dashboard, create a template from that project
   and publish it (Workspace settings, Templates page). In the
   template editor, add the variables from section 4 as template
   inputs so deployers are prompted for them, with the descriptions
   from the table.
3. Railway gives the template a code. Put the button in the README
   with that code in place of `<template-code>`:

   ```markdown
   [![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/deploy/<template-code>?utm_medium=integration&utm_source=template&utm_campaign=signseen)
   ```

A deployer then clicks the button, signs in or creates a Railway
account, fills in the prompted variables, and clicks Deploy. Railway
clones this repository into their account, creates the project from
`.railway/railway.ts`, generates the API secret (`DJANGO_SECRET_KEY`)
on first apply, provisions Postgres and Redis, and starts the
services. The deployer still has to do the first-deploy ordering in
section 5 (domains exist before the web build bakes in the API URL)
and set any `preserve()` variable they left blank.

## 2. Deploy with the CLI

Prerequisites: a Railway account, the Railway CLI, and Node.js (the
CLI evaluates `.railway/railway.ts` through the `railway` npm
package).

```bash
git clone https://github.com/OriginDevIT/SignSeen.git
cd SignSeen
npm install railway     # one-time, in the repo root
railway login
railway init            # or: railway link, to an existing project
railway config plan     # preview the diff - review it before applying
railway config apply    # apply it after reviewing the plan
```

`railway config plan` is safe: it only reads Railway state and
prints the changes, with secret values redacted. `apply` prompts
before destructive changes. Removing a resource from
`.railway/railway.ts` deletes it on the next apply, so read the plan
before confirming.

If you deploy from a fork instead of this repository, change
`OriginDevIT/SignSeen` to your fork in `.railway/railway.ts` before
applying, in all seven `github(...)` sources.

## 3. Manual import (dashboard)

If you prefer the dashboard over the CLI:

1. Create a project, then add two services from this repository:
   `api` with Root Directory `backend`, `web` with Root Directory
   `frontend`. Both build from their `Dockerfile`.
2. Add a Postgres database and a Redis database from Railway's
   database menu.
3. Add a volume to `api`, mounted at `/app/media`.
4. Copy the settings from `.railway/railway.ts` into each service by
   hand: the start commands, the pre-deploy migration on `api`, the
   healthcheck paths, and the variables in section 4. Then add the
   five cron services from section 6 the same way.

The CLI path is the maintained one; the dashboard path exists so a
deployer can see exactly what the file declares.

## 4. Environment variables

Variables marked `preserve()` in `.railway/railway.ts` are set by the
deployer in the Railway dashboard (or by the template prompts) and
are never overwritten by a later apply. A blank value means the app
default applies.

API service (`api`):

| Variable | Required | Value |
|---|---|---|
| `DATABASE_URL` | Yes, automatic | Reference to the `postgres` database. Set by the file; do not hand-edit. |
| `REDIS_URL` | Yes, automatic | Reference to the `redis` database. Set by the file; do not hand-edit. |
| `DJANGO_SECRET_KEY` | Yes, automatic | Generated once per environment on the first apply (`${{secret(50)}}`). Set by the file; do not hand-edit. |
| `DJANGO_DEBUG` | Yes | `0`. Set by the file. |
| `DJANGO_ALLOWED_HOSTS` | Yes | `${{RAILWAY_PUBLIC_DOMAIN}},healthcheck.railway.app`. Set by the file. The second entry is the host Railway's healthchecker uses - without it Django answers the check with 400 and the deploy is marked failed while the app runs fine. |
| `DJANGO_BEHIND_TLS_PROXY` | Yes | `1`. Set by the file. TLS terminates at the Railway edge. |
| `DJANGO_HSTS_SECONDS` | Yes | `31536000`. Set by the file. |
| `FRONTEND_URL` | Yes | `https://<web-domain>`, as a reference to the `web` service. Set by the file. The API builds signing, password-reset, and status links in emails from this value; left at its `http://localhost:3000` default, every emailed link points at localhost. |
| `CORS_ALLOWED_ORIGINS` | Yes | `https://<web-domain>`, as a reference to the `web` service. Set by the file. The API defaults to `http://localhost:3000,http://127.0.0.1:3000` only, so browsers block the frontend's calls until the web origin is listed. |
| `EMAIL_BACKEND` | No | `django.core.mail.backends.smtp.EmailBackend` to send real mail. Unset means the console backend: mail is only logged. |
| `EMAIL_HOST` | No | SMTP host. Unset means no mail goes out. |
| `EMAIL_PORT` | No | SMTP port (default 587). |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | No | SMTP credentials. |
| `EMAIL_USE_TLS` | No | `1` (default). |
| `DEFAULT_FROM_EMAIL` | No | Sending address, e.g. `SignSeen <hello@example.com>`. The app default names the hosted service; set your own. |
| `STRIPE_SECRET_KEY` / `STRIPE_PUBLISHABLE_KEY` / `STRIPE_PRICE_ID_MONTHLY` / `STRIPE_PRICE_ID_ANNUAL` / `STRIPE_WEBHOOK_SECRET` | No | Leave blank to run free-tier only. For premium: live keys and one Price ID per plan; register the webhook endpoint `https://<api-domain>/api/billing/webhook/`. |
| `GOOGLE_OAUTH_CLIENT_ID` | No | Same Google OAuth client ID as `NEXT_PUBLIC_GOOGLE_CLIENT_ID` on `web`. Leave unset for password-only sign-in. |

Web service (`web`):

| Variable | Required | Value |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | Yes | `https://<api-domain>`, as a reference to the `api` service. Set by the file. This is the only variable the frontend needs to work. |
| `NEXT_PUBLIC_GOOGLE_CLIENT_ID` | No | Same Google OAuth client ID as `GOOGLE_OAUTH_CLIENT_ID` on `api`. Leave unset for password-only sign-in; with no client ID the Google button is not offered. |
| `NEXT_PUBLIC_GHL_CHAT_WIDGET_ID` | No | GoHighLevel support-chat widget ID. Leave unset for no chat widget. |

The five cron services share the API's environment (database, cache,
secret key, mail, billing, `FRONTEND_URL`) - including the API's
`DJANGO_SECRET_KEY`, so stored webhook and two-step secrets decrypt
identically. They do not serve HTTP, so they set no allowed-hosts,
CORS, or proxy variables.

## 5. First-deploy order and verification

1. Apply the configuration (section 2) or deploy the template
   (section 1).
2. Generate a public domain for `api` and for `web` (each service,
   Settings, Networking, Generate Domain). Template deploys assign
   domains automatically; CLI and dashboard deploys need this step.
   The cross-service references (`NEXT_PUBLIC_API_URL`,
   `FRONTEND_URL`, `CORS_ALLOWED_ORIGINS`) only resolve once the
   domains exist.
3. Redeploy `web`. `NEXT_PUBLIC_*` values are baked into the built
   site, so the first build - which ran before the API domain
   existed - bakes in the `http://localhost:8000` fallback and every
   API call fails. Redeploying `web` after the domains exist rebuilds
   it with the real API URL. Changing a `NEXT_PUBLIC_*` variable
   later needs a redeploy to take effect, same as on Vercel.
4. Verify it works:
   1. Open the web URL - the home page loads.
   2. Sign up for a free account, then sign in again.
   3. Upload a document and place a field - the draft saves.
   4. Send it to a second email you control and complete the signing
      ceremony, including the witness photo if required.
   5. Check the sealed PDF downloads and the public verify page
      accepts it.
   6. If you configured SMTP, confirm the signer received the signed
      copy by email.
   7. Check the cron services have run on schedule (Railway shows
      the last run per cron service).

## 6. Daily jobs

| Service | Schedule (UTC) | Command |
|---|---|---|
| `cleanup-expired` | 03:15 daily | `python manage.py cleanup_expired` |
| `send-expiry-alerts` | 03:30 daily | `python manage.py send_expiry_alerts` |
| `send-signing-reminders` | Hourly | `python manage.py send_signing_reminders` |
| `enforce-billing-lifecycle` | 03:45 daily | `python manage.py enforce_billing_lifecycle` |
| `process-webhook-retries` | Every minute | `python manage.py process_webhook_retries` |

One Railway limit shapes these jobs: a volume attaches to one
service only, so the cron containers cannot mount the media volume.
The database half of every job runs correctly from a cron container.
The two jobs that also delete files - `cleanup-expired` (stale
drafts) and `enforce-billing-lifecycle` (purged accounts) - have
their file deletes silently no-op there: Django's file storage
ignores a missing file on delete, the database row is gone, and the
file stays orphaned on the `api` volume. The account's quota is
freed (it is computed from database rows), but the bytes stay on
disk until removed by hand, so watch volume usage. To run either
command where the files are, open a shell in the `api` container
(`railway ssh -s api -- python manage.py cleanup_expired`) or use
the service Console tab in the dashboard.

## Limits

- **No `railway.json`.** Railway Config as Code (`railway.json` /
  `railway.toml`) is deprecated: new services cannot opt into it,
  and Railway stops reading it on 2027-01-01. This repo defines the
  project in `.railway/railway.ts` instead, which the CLI applies
  with `railway config plan` / `railway config apply`. Railway does
  not read `.railway/` during deploys. Do not add a `railway.json`
  file.
- **Plan floor.** The project holds 7 services (api, web, 5 cron)
  plus 2 databases and a volume. That is more services than the Trial
  (5 per project) or Free (3 per project) caps allow, and cron jobs
  are a Hobby-and-up feature, so the full stack needs Hobby. A Trial
  deploy fails on the service count, not on the app.
- **Volume size vs plan.** The media volume requests 5 GB, the Hobby
  cap per volume. Trial and Free cap volumes at 0.5 GB - lower
  `sizeMB` in `.railway/railway.ts` or upgrade to Hobby if apply
  complains about volume size.
- **One service per volume.** See section 6: the cron containers
  cannot see the media files.
- **No bundled SMTP.** See section 0: mail needs an external SMTP
  account, or signers receive no copies.
- **Build-time variables.** See section 5 step 3: changing a
  `NEXT_PUBLIC_*` variable needs a `web` redeploy.
- **Rate limits share one client-address bucket.** This
  deployment shape sets no client-IP trust flag
  (`TRUST_CF_CONNECTING_IP` / `TRUST_PROXY_FORWARDED_FOR` stay
  off), so the API resolves every request's client address to
  `REMOTE_ADDR` - the platform proxy in front of the API, not
  the visitor. Address-keyed rate limits are therefore
  effectively shared across all clients: public verification
  (1 per minute, 20 per hour per client address) is one bucket
  for the whole deployment, so one visitor's checks can rate
  limit everyone else's, and the login-failure, signup, and
  password-reset limits (keyed on email plus client address)
  count attempts from any source toward the same bucket for a
  given email. Setting `TRUST_PROXY_FORWARDED_FOR=1` is not a
  fix for this shape: that flag is only safe behind a proxy
  that overwrites `X-Forwarded-For` with a single value, and
  where the platform proxy appends to the header instead, the
  multi-value chain is rejected and resolution still falls
  back to `REMOTE_ADDR`. A trusted-proxy hop-count setting that
  would resolve the real client address behind appending
  platform proxies is tracked in issue #366. Putting Cloudflare
  in front of the deployment (with the origin not reachable
  around it) and setting `TRUST_CF_CONNECTING_IP=1` is the
  current way to get per-client buckets.
- **Framing denied except for the embed route.** Every page is
  served with `X-Frame-Options: DENY` and a CSP
  `frame-ancestors 'none'`, except `/embed/*`, which has no
  `X-Frame-Options` and a CSP `frame-ancestors` allowing https
  parents (plus http localhost for development), so embedded
  signing ([docs/embedded-signing.md](embedded-signing.md)) keeps
  working inside a host application's iframe. The API also keeps
  `X-Frame-Options: DENY`.
- **Private networking is open inside the project.** Any service in
  the same Railway project can reach the API port over the private
  network without going through the edge. Keep untrusted workloads
  out of the project.
- **Preview environments replicate the stack, not the data.** A
  Railway PR environment replicates the whole base environment
  (services, networking, variables) with fresh, empty databases -
  migrations run through the pre-deploy command, but no production
  data is copied. Variables are copied from the base (production by
  default), so a preview carries production credentials unless the
  project changes the PR base to staging, and sealed variables are
  not copied at all. Treat preview URLs as production-adjacent, not
  as sandboxes.

## Costs

Railway bills a monthly plan fee plus metered usage; the fee counts
as usage credit, so each month you pay the fee or your usage,
whichever is higher. Included usage does not roll over.

- **Trial ($0)** is a one-time $5 credit for 30 days, no card
  needed. It does not fit the full stack (see Limits) - use it to
  try the deploy, then upgrade.
- **Hobby ($5 per month)** includes $5 of usage. This is the floor
  for the full stack.
- **Pro ($20 per month per workspace)** includes $20 of usage, and
  is priced per workspace, not per seat.

Usage rates: about $20 per vCPU per month, $10 per GB of memory per
month, $0.15 per GB of volume storage per month, and $0.05 per GB of
network egress, metered per second on what each service actually
uses. A service holding a full vCPU and 1 GB of RAM around the clock
costs about $30 a month in resources, against a $5 Hobby
subscription - but a quiet service meters far less, since Railway
bills actual consumption, not the plan limits. Set a hard usage
limit in the Railway dashboard (minimum $10) to cap the bill; it
takes every workload offline at the limit, with email alerts at 75%
and 90% on the way.

Prices, allowances, and plan caps change; confirm the current
figures at <https://railway.com/pricing> before budgeting. (Checked
December 2026.)

## Troubleshooting

- **Deploy marked failed but the app runs:** the healthcheck
  answered 400. `DJANGO_ALLOWED_HOSTS` must include
  `healthcheck.railway.app` - Railway's checker uses that host, and
  Django refuses any host not on the list. Check the `api` logs for
  `DisallowedHost`.
- **Pages load but sign-in / dashboard calls fail, or calls go to
  `localhost:8000`:** `NEXT_PUBLIC_API_URL` was baked in before the
  API domain existed. Generate the `api` domain, then redeploy `web`
  - editing the variable alone does not rebuild the site.
- **CORS errors in the browser console:** the web origin is not in
  the API's `CORS_ALLOWED_ORIGINS`. It is set by reference in
  `.railway/railway.ts`; if you changed the web domain by hand,
  update the reference and redeploy `api`.
- **Emailed signing links point at localhost:** the API's
  `FRONTEND_URL` is still its default. It is set by reference in
  `.railway/railway.ts`; if you changed the web domain by hand,
  update the reference and redeploy `api`.
- **Signers get no email:** SMTP is not configured on the API -
  mail is only logged to the API console. Set `EMAIL_BACKEND` to the
  SMTP backend and `EMAIL_HOST` and friends on the `api` service
  (and the cron services, which share the same variables through the
  file).
- **Apply fails on service or volume size:** the plan is Trial or
  Free. See Limits - the full stack needs Hobby.
- **Build fails with a Dockerfile error:** the service's Root
  Directory is wrong. `api` must be `backend`, `web` must be
  `frontend`; the Dockerfiles live in those directories.
- **Cron service never runs:** check its schedule in
  `.railway/railway.ts` and its last run in the dashboard. Cron
  services run their start command and exit; a non-zero exit is a
  failed run, retried per the restart policy.
- **Orphaned files fill the volume:** see section 6. The two
  file-deleting jobs cannot delete from a cron container; reclaim by
  comparing the volume contents against the database, or run the
  command inside the `api` container.

## Fresh-account end-to-end test

Fresh-account end-to-end test: not yet run. The IaC file has been
validated locally only (it typechecks against the Railway TypeScript
SDK and evaluates to the expected project graph: 10 resources, with
the database and cache references, the generated secret, the volume
mount, the pre-deploy migration, the healthchecks, and all five cron
schedules). A full click-through from a fresh Railway account -
template deploy or CLI apply, plus the section 5 verification - is
still an owner step, as is publishing the template that mints the
Deploy button URL.
