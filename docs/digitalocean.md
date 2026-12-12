# Deploy the full stack to DigitalOcean App Platform

DigitalOcean App Platform hosts the whole stack as one app: the
Django API and the Next.js web app behind a single domain, plus a
Postgres database and the five daily lifecycle jobs as scheduled
jobs. The configuration lives in `.do/app.yaml` (for `doctl` and
dashboard import) and `.do/deploy.template.yaml` (the same spec,
nested under `spec:`, for the Deploy to DigitalOcean button).

This is the full-stack counterpart to
[docs/vercel.md](vercel.md), which hosts the web app only and needs
an already-running API. On DigitalOcean there is no separate API
host to provision first: the button (or `doctl`) creates the API,
the web app, the database, and the jobs together.

Read the Limits section before deploying: App Platform has no
persistent storage, so uploaded documents, evidence photos, and
sealed PDFs are wiped on every redeploy and restart. This path is
for trying the app out, not for keeping signed documents - see
Limits.

## 0. What gets provisioned

| Resource | What it is | Where it lives |
|---|---|---|
| `api` | Django API behind gunicorn (2 workers). Migrations run as a pre-deploy job, so a failed migration stops the deploy. Healthcheck: `/api/health/`. | App Platform service, `backend/` |
| `web` | Next.js web app, production build. Healthcheck: `/`. | App Platform service, `frontend/` |
| `db` | Development Postgres database, 512 MB, $7 a month. The API reads it as `DATABASE_URL`; the frontend never talks to it. No backups; deleted if the app is deleted. | Dev database in the app |
| Scheduled jobs | `cleanup-expired`, `send-expiry-alerts`, `send-signing-reminders`, `enforce-billing-lifecycle`, `process-webhook-retries` - the same five jobs as [docs/self-hosting.md](self-hosting.md) section 4, on the same schedules except the webhook job (see section 6). | Scheduled jobs on the app |
| Migrations | `migrate`, a pre-deploy job: `python manage.py migrate`. | Job on the app |

The two services share one domain. The edge routes `/api/*` to
the API service (with the `/api` prefix kept, so the API sees its
own paths) and everything else to the web service. The browser
therefore calls the API on the same origin, and the API builds
links and allows CORS from the app's own URL (`${APP_URL}`).

There is no media volume. App Platform has no persistent volumes:
uploaded documents, evidence photos, and sealed PDFs live on the
API container's local disk (`MEDIA_ROOT`, `/app/media`) and are
lost on every redeploy and restart. Free accounts are capped at
100 MB total storage, premium at 5 GB (enforced by the API from
database rows), and documents are capped at 25 MB each - but the
cap is about what the database records, not files that survive:
after a redeploy the rows still say a sealed PDF exists while the
file itself is gone. See Limits.

External services DigitalOcean does NOT provide - provision these
first, or accept the stated fallback:

| Dependency | What to provision | If you skip it |
|---|---|---|
| Mail | An SMTP account (`EMAIL_HOST` and friends). App Platform has no bundled SMTP. | Mail is only logged to the API console and **signers receive no copies** (signed-copy delivery and password resets do not go out). |
| Storage | Nothing to provision: the app has no object-storage backend, so there is no Spaces bucket to point it at. Adding one needs an S3 storage backend in the app, which is out of scope for this deploy. | Uploads live on the ephemeral disk and are wiped on every redeploy and restart (see Limits). |
| Cache | Optional. A managed Valkey (Redis) cluster, set as `REDIS_URL` on the API service and the jobs. App Platform dev databases are Postgres-only, so there is no dev cache to add in the spec. | Shared cache for the verify rate limiter and the login-failure counter; without it the API falls back to a per-process cache, so the two gunicorn workers count separately. |
| Database (production) | Optional. A managed Postgres cluster, created first and attached by changing the `db` entry in `.do/app.yaml` to `production: true` with its `cluster_name`. The button cannot connect to a managed database - it only creates dev databases. | The dev database has no backups and is deleted with the app. |
| Stripe | Optional. A secret key, a publishable key, one Price ID per plan (monthly/annual), and a webhook signing secret. Register the webhook endpoint `https://<app-domain>/api/billing/webhook/` in the Stripe dashboard. | Billing endpoints answer 503 and the app runs free-tier only. |
| Google sign-in | Optional. One OAuth client ID, set as both `GOOGLE_OAUTH_CLIENT_ID` (API) and `NEXT_PUBLIC_GOOGLE_CLIENT_ID` (web build-time value). | Password-only sign-in; with no client ID the Google button is not offered. |
| Support chat | Optional. A GoHighLevel widget ID (`NEXT_PUBLIC_GHL_CHAT_WIDGET_ID`, a web build-time value). | No chat widget. |

## 1. One-click deploy (Deploy to DigitalOcean button)

[![Deploy to DO](https://www.deploytodo.com/do-btn-blue.svg)](https://cloud.digitalocean.com/apps/new?repo=https://github.com/OriginDevIT/SignSeen/tree/main)

The button sends you to the DigitalOcean control panel, which
reads `.do/deploy.template.yaml` from the `main` branch and shows
the app it defines: the `api` and `web` services, the `migrate`
job, the five scheduled jobs, and the `db` development database.
Before it deploys, it prompts for the environment variables listed
in the template - fill in at least these two:

1. `DJANGO_SECRET_KEY` - generate one and paste it in. Never
   deploy with the placeholder in the template:
   `python3 -c "import secrets; print(secrets.token_urlsafe(50))"`
2. `NEXT_PUBLIC_API_URL` - leave the placeholder for now (the
   app's domain does not exist yet); fix it in section 5, step 3.

The other prompted variables can stay blank: blank means the app
default applies (console mail, free-tier billing, password-only
sign-in, per-process cache). Then click **Deploy**. The app
deploys in a few minutes: the pre-deploy job runs migrations, then
the two services start.

If you deploy from a fork instead of this repository, the button
URL stays the same shape with your fork in place of
`OriginDevIT/SignSeen` - and the `git:` blocks in
`.do/deploy.template.yaml` (plus the `github:` blocks in
`.do/app.yaml`) must name your fork too.

The button only creates dev databases, and its documented
combinations are one service plus a dev database - this template
carries two services and six jobs, which the fresh-account test
has not yet confirmed the button accepts (see Limits). If the
button refuses the template, deploy from `.do/app.yaml` with
`doctl` instead (section 2).

## 2. Deploy with doctl

Prerequisites: a DigitalOcean account, `doctl` (DigitalOcean's
CLI), and a card on file (App Platform services are billed, see
Costs - there is no free container tier for services).

```bash
git clone https://github.com/OriginDevIT/SignSeen.git
cd SignSeen
doctl auth init
doctl apps create --spec .do/app.yaml
```

That creates the app from the spec: both services, the migrate
job, the five scheduled jobs, and the dev database. Then finish
the two values the spec cannot fill in itself, in the dashboard
(section 4): open the app, go to **Settings**, pick the `api`
component, and set `DJANGO_SECRET_KEY` under **Environment
Variables** (mark it encrypted); pick the `web` component and set
`NEXT_PUBLIC_API_URL` to `https://<app-domain>` (build-time
scope), then redeploy `web` from the **Deployments** tab
(section 5, step 3). `doctl` has no command that sets a single
environment variable without resubmitting the whole spec, so
editing the two values in place in the dashboard - rather than
editing the spec file and re-applying it - is the least
surprising way to set them.

Validate the spec locally before creating or updating an app (no
account needed):

```bash
doctl apps spec validate --schema-only .do/app.yaml
```

## 3. Manual import (dashboard)

If you prefer the dashboard over the button or `doctl`:

1. In DigitalOcean: **Apps > Create App**, pick this repository
   (GitHub), branch `main`.
2. Add two components from the repository: `api` with Source
   Directory `backend`, `web` with Source Directory `frontend`.
   Both build from their `Dockerfile`.
3. Add a Postgres dev database named `db` from the app's
   **Add resources** menu.
4. Copy the settings from `.do/app.yaml` into each component by
   hand: the run commands, the healthcheck paths, the routes
   (`/api` with the prefix preserved on `api`, `/` on `web`),
   the instance sizes, and the variables in section 4. Then add
   the `migrate` pre-deploy job and the five scheduled jobs from
   section 6 the same way.
5. Set `DJANGO_SECRET_KEY` and `NEXT_PUBLIC_API_URL` as in
   section 2, then deploy.

The spec files are the maintained path; the dashboard path exists
so a deployer can see exactly what the files declare.

## 4. Environment variables

Variables listed in the spec with a blank value mean the app
default applies. Variables the spec omits also mean the app
default applies - they are omitted on purpose, not forgotten:

- `DJANGO_ALLOWED_HOSTS` is set by the spec:
  `.ondigitalocean.app` on the API service, `localhost` on the
  jobs (which serve no HTTP). The app refuses to start with the
  wildcard host list when `DEBUG` is off; health checks need no
  entry, because `/api/health/` answers without host validation
  even though the checks arrive at the container's internal IP.
  Add a custom domain to the API value when one is attached.
- `EMAIL_BACKEND`, `EMAIL_PORT`, `EMAIL_USE_TLS` are omitted:
  the app defaults (console backend, port 587, TLS on) are the
  desired values. Set `EMAIL_BACKEND` to the SMTP backend in the
  dashboard only when you configure real mail - a blank
  `EMAIL_BACKEND` in the spec would break mail sending instead
  of falling back to the console backend.
- `TWO_STEP_ENCRYPTION_KEY` and `WEBHOOK_ENCRYPTION_KEY` are
  omitted: when unset, both are derived from
  `DJANGO_SECRET_KEY`, so the API and the jobs decrypt
  identically. If you set one on the API service, set the same
  value on every job that uses it.

API service (`api`):

| Variable | Required | Value |
|---|---|---|
| `DATABASE_URL` | Yes, automatic | `${db.DATABASE_URL}`. Set by the spec; do not hand-edit. DigitalOcean's URL carries `?sslmode=require`; the app's settings parse only the URL parts and drop the query string, but the connection still negotiates TLS because libpq defaults to `sslmode=prefer`. |
| `REDIS_URL` | No | Connection string of a managed Valkey cluster you provisioned. Unset means the per-process cache fallback. |
| `DJANGO_SECRET_KEY` | Yes | Generated once per app (section 1). Set it by hand; the spec cannot generate it, and the placeholder must be replaced before the first deploy. |
| `DJANGO_DEBUG` | Yes | `0`. Set by the spec. |
| `DJANGO_BEHIND_TLS_PROXY` | Yes | `1`. Set by the spec. TLS terminates at the DigitalOcean edge. |
| `DJANGO_HSTS_SECONDS` | Yes | `31536000`. Set by the spec. |
| `FRONTEND_URL` | Yes | `${APP_URL}`. Set by the spec. The API builds signing, password-reset, and status links in emails from this value; left at its `http://localhost:3000` default, every emailed link points at localhost. |
| `CORS_ALLOWED_ORIGINS` | Yes | `${APP_URL}`. Set by the spec. The API defaults to `http://localhost:3000,http://127.0.0.1:3000` only, so browsers block the frontend's calls until the web origin is listed. |
| `EMAIL_HOST` | No | SMTP host. Unset means no mail goes out. |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | No | SMTP credentials. |
| `DEFAULT_FROM_EMAIL` | No | Sending address, e.g. `SignSeen <hello@example.com>`. The app default names the hosted service; set your own. |
| `STRIPE_SECRET_KEY` / `STRIPE_PUBLISHABLE_KEY` / `STRIPE_PRICE_ID_MONTHLY` / `STRIPE_PRICE_ID_ANNUAL` / `STRIPE_WEBHOOK_SECRET` | No | Leave blank to run free-tier only. For premium: live keys and one Price ID per plan; register the webhook endpoint `https://<app-domain>/api/billing/webhook/`. |
| `GOOGLE_OAUTH_CLIENT_ID` | No | Same Google OAuth client ID as `NEXT_PUBLIC_GOOGLE_CLIENT_ID` on `web`. Leave unset for password-only sign-in. |

Web service (`web`):

| Variable | Required | Value |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | Yes | `https://<app-domain>` - this app's own domain, with no path after it: the frontend calls `${API_BASE}/api/...` and the edge routes `/api/*` to the API service. A **build-time** value, not a secret: set it in the dashboard after the app exists and redeploy `web` (section 5, step 3). Bindable variables (`${APP_URL}`) are not available to Dockerfile builds, so the spec cannot fill this in by itself. This is the only variable the frontend needs to work. |
| `NEXT_PUBLIC_GOOGLE_CLIENT_ID` | No | Same Google OAuth client ID as `GOOGLE_OAUTH_CLIENT_ID` on the API. Also a build-time value. Leave unset for password-only sign-in; with no client ID the Google button is not offered. |
| `NEXT_PUBLIC_GHL_CHAT_WIDGET_ID` | No | GoHighLevel support-chat widget ID. Also a build-time value. Leave unset for no chat widget. |

The scheduled jobs in section 6 run the API app's image, so
they carry the API's environment - including
`DJANGO_SECRET_KEY`, so stored webhook and two-step secrets
decrypt identically. They do not serve HTTP, so they set no
allowed-hosts, CORS, or proxy variables. The migrate job carries
only `DATABASE_URL` and `DJANGO_SECRET_KEY`: migrations touch
the database and nothing else.

## 5. First-deploy order and verification

1. Create the app (button in section 1, or `doctl` in
   section 2). The pre-deploy job runs migrations before the
   first deploy, and it needs `DATABASE_URL` to exist - the dev
   database in the spec provides it.
2. Set `DJANGO_SECRET_KEY` on the `api` component (section 1).
3. Set `NEXT_PUBLIC_API_URL` on the `web` component to
   `https://<app-domain>` and redeploy `web`.
   `NEXT_PUBLIC_*` values are baked into the built site, so the
   first build - which ran before the app's domain existed -
   bakes in the `https://<your-app>.ondigitalocean.app`
   placeholder and every API call fails. Redeploying `web` after
   the domain exists rebuilds it with the real API origin.
   Changing a `NEXT_PUBLIC_*` value later needs a redeploy to
   take effect, same as on Vercel.
4. Verify it works:
   1. Open the web URL - the home page loads.
   2. Sign up for a free account, then sign in again.
   3. Upload a document and place a field - the draft saves.
   4. Send it to a second email you control and complete the
      signing ceremony, including the witness photo if required.
   5. Check the sealed PDF downloads and the public verify page
      accepts it. Do this **before** the next deploy: the file
      lives on the API container's ephemeral disk, so a redeploy
      wipes it (see Limits).
   6. If you configured SMTP, confirm the signer received the
      signed copy by email.
   7. Check the scheduled jobs have run (the app's **Activity**
      tab, **Jobs**).

## 6. Daily jobs

| Job | Schedule (UTC) | Command |
|---|---|---|
| `cleanup-expired` | 03:15 daily | `python manage.py cleanup_expired` |
| `send-expiry-alerts` | 03:30 daily | `python manage.py send_expiry_alerts` |
| `send-signing-reminders` | Hourly | `python manage.py send_signing_reminders` |
| `enforce-billing-lifecycle` | 03:45 daily | `python manage.py enforce_billing_lifecycle` |
| `process-webhook-retries` | Every 15 minutes | `python manage.py process_webhook_retries` |

Four of the five jobs keep their exact self-hosting schedules.
The exception is `process-webhook-retries`: the self-hosting
schedule is every minute, and App Platform's shortest cron
interval is 15 minutes. A failed delivery still retries - the
command attempts every delivery whose next attempt is due - but
its first retry waits up to 15 minutes instead of a minute (the
backoff is 1m, 5m, 15m, 1h, 6h). Webhook deliveries arrive late
on DigitalOcean, not lost.

One DigitalOcean limit shapes these jobs the same way it shapes
Railway's and Fly.io's: a job runs in its own container, so it
cannot see the API container's disk. The database half of every
job runs correctly from a job container. The two jobs that also
delete files - `cleanup-expired` (stale drafts) and
`enforce-billing-lifecycle` (purged accounts) - have their file
deletes silently no-op there: Django's file storage ignores a
missing file on delete, the database row is gone, and the file
stays orphaned on the API container's disk - until the next
redeploy wipes the whole disk anyway. The account's quota is
freed (it is computed from database rows).

Scheduled jobs are billed only for the time they are running;
you are not billed while a job is idle between runs.

## Limits

- **No persistent storage - the binding limit.** App Platform
  has no volumes, and the local filesystem is ephemeral: every
  file the API writes (uploaded documents, evidence photos,
  sealed PDFs) is lost on redeploy, restart, and scale events.
  The database rows survive, so after a redeploy the app still
  lists documents whose files are gone, and sealed-PDF downloads
  fail. This is why this path is for trying the app out, not for
  keeping signed documents. For documents that must survive a
  deploy, use a host with persistent storage (the compose stack
  in [docs/self-hosting.md](self-hosting.md), Railway in
  [docs/railway.md](railway.md), or Fly.io in
  [docs/flyio.md](flyio.md)). There is no Spaces bucket to add:
  the app has no object-storage backend.
- **Dev database has no backups.** The `db` database in the
  spec is a development database: 512 MB, not backed up, and
  deleted if the app is deleted. Use a managed Postgres cluster
  for anything real (section 0) - and back the database up
  before deleting the app, or the data goes with it.
- **Button combinations.** DigitalOcean documents the Deploy
  button for one service (plus a dev database); this template
  carries two services and six jobs. It follows the same
  template format as multi-service templates that use the
  button, but no fresh-account test has confirmed the button
  accepts it yet. If the button refuses the template, deploy
  from `.do/app.yaml` with `doctl` (section 2).
- **No bundled SMTP, no bundled cache.** See section 0: mail
  needs an external SMTP account, or signers receive no copies;
  the cache needs a managed Valkey cluster, or the app runs on
  the per-process cache fallback.
- **Build-time variables.** See section 5 step 3: changing a
  `NEXT_PUBLIC_*` value needs a `web` redeploy, and bindable
  variables are not available to Dockerfile builds - the API
  origin must be typed in by hand after the app exists.
- **Webhook retries run every 15 minutes, not every minute.**
  See section 6.
- **`DJANGO_ALLOWED_HOSTS` is the App Platform suffix.** See
  section 4: add a custom domain to the API value when one is
  attached.
- **One region.** The app runs in one region (`nyc` in the
  spec); change `region` in the spec before creating the app if
  you want another.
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
- **Private networking is open inside the app.** Any component
  in the same app can reach the API over the private network
  without going through the edge. Keep untrusted workloads out
  of the app.

## Costs

App Platform bills per component, per second with a monthly cap,
plus databases. At the list prices below, the always-on stack
with the dev database is about **$24 a month**:

| Item | Cost |
|---|---|
| API service, 1 vCPU / 1 GB, always on | $12 / month |
| Web service, 1 vCPU / 512 MB, always on | $5 / month |
| Dev Postgres database, 512 MB | $7 / month |
| Scheduled jobs (5) + migrate job | Billed per second while running only - minutes a day |
| Egress beyond the included transfer (150 GB on the API size, 50 GB on the web size) | $0.02 / GB |
| **Total, always-on stack with the dev database** | **About $24 / month** |

Upgrades from there: a managed Postgres cluster instead of the
dev database starts at $15.15 a month (about $32 a month for the
stack), and a managed Valkey cluster starts at $15 a month on top
of that. There is no free tier for services - static sites only -
so the full stack bills from the first deployment.

Prices, allowances, and plan caps change; confirm the current
figures at <https://www.digitalocean.com/pricing/app-platform>
and <https://www.digitalocean.com/pricing/managed-databases>
before budgeting. (Checked December 2026.)

## Troubleshooting

- **Pages load but sign-in / dashboard calls fail, or calls go
  to `<your-app>.ondigitalocean.app`:** `NEXT_PUBLIC_API_URL`
  is still the placeholder from the spec. Set it to
  `https://<app-domain>` on the `web` component and redeploy
  `web` - editing a runtime variable alone does not rebuild the
  site, because runtime variables are not visible to the build.
- **Calls go to `localhost:8000`:** the web build ran with no
  `NEXT_PUBLIC_API_URL` at all. Same fix as above; also check
  `frontend/Dockerfile` declares the `ARG` lines (without them
  the build argument never reaches `npm run build`).
- **CORS errors in the browser console:** the web origin is not
  in the API's `CORS_ALLOWED_ORIGINS`. It is `${APP_URL}` in the
  spec; if you changed the app's primary domain, update it and
  redeploy the API service.
- **Emailed signing links point at localhost:** the API's
  `FRONTEND_URL` is still its default. It is `${APP_URL}` in the
  spec; if the app's primary domain changed, redeploy the API
  service.
- **Signers get no email:** SMTP is not configured on the API
  app - mail is only logged to the API console. Set
  `EMAIL_BACKEND` to the SMTP backend and `EMAIL_HOST` and
  friends on the `api` component (and the mail-sending jobs,
  which carry the same variables through the spec).
- **Deploy fails in the migrate job:** the database is not up
  yet or `DATABASE_URL` is wrong. Check the job's logs in the
  **Activity** tab; the dev database is created with the app,
  so a migrate failure usually means the database entry in the
  spec was changed to a managed cluster that does not exist yet.
- **Deploy is marked failed but the app answers:** check the
  healthcheck logs. The API healthcheck is `/api/health/` on
  port 8000 and the web healthcheck is `/` on port 3000; a
  wrong `http_port` or a route that sends `/api/*` to the web
  service makes the checks fail while the app runs fine.
- **Sealed PDF download fails after a redeploy:** the file was
  on the API container's ephemeral disk. See Limits - the
  document must be re-uploaded, or the deployment moved to a
  host with persistent storage.
- **Button refuses the template:** deploy from `.do/app.yaml`
  with `doctl` (section 2) and report what the button said, so
  the template can be fixed.
- **Scheduled job never runs:** check its schedule in
  `.do/app.yaml` and its last run in the **Activity** tab under
  **Jobs**. A job that exits non-zero is a failed run; check its
  logs for the management command's error.

## Fresh-account end-to-end test

Fresh-account end-to-end test: not yet run. Both spec files have
been validated locally only (`doctl apps spec validate
--schema-only` passes for `.do/app.yaml` and for the spec inside
`.do/deploy.template.yaml`; the two specs are identical except
for their `github:` / `git:` source blocks; the ports match the
Dockerfiles; the healthcheck paths match the app; the job
commands and schedules match
[docs/self-hosting.md](self-hosting.md) section 4 except the
webhook job's 15-minute floor; the routes send `/api/*` to the
API service with its prefix kept). A full click-through from a
fresh DigitalOcean account - button deploy, plus the section 5
verification - is still an owner step, as is confirming the
button accepts the two-service template.
