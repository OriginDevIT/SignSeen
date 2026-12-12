# Deploy the full stack to Fly.io

Fly.io hosts the whole stack as two apps: the Django API and the
Next.js web app, each with its own `fly.toml` in this repo
(`backend/fly.toml`, `frontend/fly.toml`), plus a Managed Postgres
cluster, an Upstash Redis database, and a media volume. The five
daily lifecycle jobs run as scheduled machines on the API app.

This is the full-stack counterpart to
[docs/vercel.md](vercel.md), which hosts the web app only and needs
an already-running API. On Fly.io there is no separate API host to
provision first: the two apps, the database, the cache, and the
storage are all created from this guide.

Fly.io has no template or Deploy button URL (unlike Railway or
Vercel): there is no button to mint or link. The one-click path is
the Fly.io dashboard's Launch UI, which connects to GitHub and
deploys from the repo's `fly.toml` files - see section 1. The CLI
path in section 2 does the same thing from a terminal, and is the
maintained one: every step is a command you can read before running.

## 0. What gets provisioned

| Resource | What it is | Where it lives |
|---|---|---|
| `signseen-api` | Django API behind gunicorn (2 workers). Migrations run as a release command, so a failed migration stops the deploy. Healthcheck: `/api/health/`. | Fly.io app, `backend/` |
| `signseen-web` | Next.js web app, production build. Healthcheck: `/`. | Fly.io app, `frontend/` |
| Managed Postgres | Fly Managed Postgres, Developer plan. `fly mpg attach` sets `DATABASE_URL` on the API app; the frontend never talks to it. | Managed Postgres cluster |
| Upstash Redis | Upstash Redis, pay-as-you-go. Shared cache for the verify rate limiter and the login-failure counter; without it the API falls back to a per-process cache. | Upstash database in your Fly.io organization |
| `signseen_media` | 5 GB persistent volume, mounted at `/app/media` on the API app (MEDIA_ROOT). Uploaded documents, evidence photos, and sealed PDFs live here. Free accounts are capped at 100 MB total storage, premium at 5 GB (enforced by the API). Documents are capped at 25 MB each. | Fly.io volume |
| Scheduled machines | `cleanup-expired`, `send-expiry-alerts`, `send-signing-reminders`, `process-webhook-retries`, `enforce-billing-lifecycle` - the same five jobs as [docs/self-hosting.md](self-hosting.md) section 4, on Fly.io's fuzzy schedules (see section 6). | Scheduled machines on the API app |

External services Fly.io does NOT provide - provision these
first, or accept the stated fallback:

| Dependency | What to provision | If you skip it |
|---|---|---|
| Mail | An SMTP account (`EMAIL_HOST` and friends). Fly.io has no bundled SMTP. | Mail is only logged to the API console and **signers receive no copies** (signed-copy delivery and password resets do not go out). |
| Stripe | Optional. A secret key, a publishable key, one Price ID per plan (monthly/annual), and a webhook signing secret. Register the webhook endpoint `https://<api-app>.fly.dev/api/billing/webhook/` in the Stripe dashboard. | Billing endpoints answer 503 and the app runs free-tier only. |
| Google sign-in | Optional. One OAuth client ID, set as both `GOOGLE_OAUTH_CLIENT_ID` (API secret) and `NEXT_PUBLIC_GOOGLE_CLIENT_ID` (web build argument). | Password-only sign-in; with no client ID the Google button is not offered. |
| Support chat | Optional. A GoHighLevel widget ID (`NEXT_PUBLIC_GHL_CHAT_WIDGET_ID`, a web build argument). | No chat widget. |

## 1. One-click deploy (dashboard Launch UI)

In the Fly.io dashboard: **Launch an App -> From GitHub**, and pick
this repository. Fly.io installs its GitHub App on the repository
owner if it is not installed yet, then reads the `fly.toml` at the
config path you give it and deploys that app.

Launch the two apps separately, API first:

1. Launch the API app: repository `OriginDevIT/SignSeen`, config
   path `backend/fly.toml`, working directory `backend`. Accept the
   prompted app name (`signseen-api`) or pick your own - if you
   rename it, the web app's build argument in step 2 and the
   `DJANGO_ALLOWED_HOSTS` value in `backend/fly.toml` must name
   the new hostname instead.
2. In the API app, finish the provisioning in section 2 steps 2-4
   (Managed Postgres, volume, secrets). The Launch UI creates the
   app and its first machine; the database, the volume, and the
   secrets are still separate steps.
3. Launch the web app: repository `OriginDevIT/SignSeen`, config
   path `frontend/fly.toml`, working directory `frontend`. Set the
   `NEXT_PUBLIC_API_URL` build argument to your API app's public
   URL (`https://<api-app>.fly.dev`) before the first build - it is
   baked into the built site (see section 5).

A deployer then has a running stack without touching a terminal,
except for the scheduled machines in section 6, which are created
with flyctl.

## 2. Deploy with the CLI

Prerequisites: a Fly.io account, flyctl, and a card on file (the
Free plan needs one - see Costs).

```bash
git clone https://github.com/OriginDevIT/SignSeen.git
cd SignSeen
fly auth login
```

### API app

```bash
cd backend
# Create the app from this directory's fly.toml, one machine.
fly launch --copy-config --ha=false
# Managed Postgres, Developer plan ($4/month, inside the Free
# plan's $5 usage). Needs flyctl v0.5.15 or later. Pick your
# organization, region, and the Developer plan when prompted.
fly mpg create
# Attach it: sets DATABASE_URL on the API app. Use the cluster ID
# fly mpg create printed.
fly mpg attach <cluster-id> -a signseen-api
# Media volume, 5 GB. (fly launch also creates it from the
# initial_size in backend/fly.toml if it does not exist yet.)
fly volumes create signseen_media --size 5 --region ord -a signseen-api
# Secrets. DATABASE_URL is already set by the attach step; never
# set it by hand. Generate the secret key once and keep it: the
# scheduled machines in section 6 read the same value.
fly secrets set DJANGO_SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_urlsafe(50))") -a signseen-api
# Optional: real mail, premium billing, Google sign-in (see section 4).
fly secrets set EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend EMAIL_HOST=<smtp-host> EMAIL_HOST_USER=<user> EMAIL_HOST_PASSWORD=<password> DEFAULT_FROM_EMAIL="SignSeen <hello@example.com>" -a signseen-api
fly deploy --ha=false
cd ..
```

If you deploy from a fork instead of this repository, the app
names stay the same - only the repository you cloned changes.

### Web app

```bash
cd frontend
fly launch --copy-config --ha=false
# The API URL is baked into the built site, so pass it as a build
# argument on the first deploy (and on any later deploy that
# changes it). frontend/fly.toml already carries the default
# (https://signseen-api.fly.dev); --build-arg overrides it when
# your API app has a different name.
fly deploy --ha=false --build-arg NEXT_PUBLIC_API_URL=https://signseen-api.fly.dev
cd ..
```

`fly deploy` creates two machines per app by default; `--ha=false`
keeps one machine per app, which is what the cost in this guide
assumes and what the single media volume allows.

## 3. Manual import (dashboard)

If you prefer the dashboard over the CLI for the apps themselves:

1. Create two apps from this repository with the Launch UI in
   section 1, one per `fly.toml` (`backend/fly.toml`,
   `frontend/fly.toml`).
2. Create a Managed Postgres cluster (dashboard, Managed Postgres)
   on the Developer plan, then attach it to the API app - attaching
   sets `DATABASE_URL`.
3. Create a volume named `signseen_media` (5 GB) in the API app's
   region and confirm `backend/fly.toml` mounts it at `/app/media`.
4. Set the secrets from section 4 in each app's dashboard (or with
   `fly secrets set`), then deploy each app. Add the four scheduled
   machines from section 6 with flyctl.

The CLI path is the maintained one; the dashboard path exists so a
deployer can see exactly what the files declare.

## 4. Environment variables

Secrets are set with `fly secrets set -a <app>` (or in the
dashboard); `[env]` values in the `fly.toml` files are the
non-secret defaults. A blank secret means the app default applies.

API app (`signseen-api`):

| Variable | Required | Value |
|---|---|---|
| `DATABASE_URL` | Yes, automatic | Set by `fly mpg attach`. Do not hand-edit. |
| `REDIS_URL` | No | Connection string from `fly redis status <name>` (see below), set as a secret. Unset means the per-process cache fallback. |
| `DJANGO_SECRET_KEY` | Yes | Generated once per app (`fly secrets set`, section 2). Set it by hand; the file cannot generate it. |
| `DJANGO_DEBUG` | Yes | `0`. Set by the file. |
| `DJANGO_ALLOWED_HOSTS` | Yes | `<api-app>.fly.dev`. Set by the file (default `signseen-api.fly.dev`); change it if the API app has a different name. Health checks run over the private network, so no healthchecker host is needed. |
| `DJANGO_BEHIND_TLS_PROXY` | Yes | `1`. Set by the file. TLS terminates at the Fly edge. |
| `DJANGO_HSTS_SECONDS` | Yes | `31536000`. Set by the file. |
| `FRONTEND_URL` | Yes | `https://<web-app>.fly.dev`. Set by the file (default `https://signseen-web.fly.dev`). The API builds signing, password-reset, and status links in emails from this value; left at its `http://localhost:3000` default, every emailed link points at localhost. |
| `CORS_ALLOWED_ORIGINS` | Yes | `https://<web-app>.fly.dev`. Set by the file. The API defaults to `http://localhost:3000,http://127.0.0.1:3000` only, so browsers block the frontend's calls until the web origin is listed. |
| `EMAIL_BACKEND` | No | `django.core.mail.backends.smtp.EmailBackend` to send real mail. Unset means the console backend: mail is only logged. |
| `EMAIL_HOST` | No | SMTP host. Unset means no mail goes out. |
| `EMAIL_PORT` | No | SMTP port (default 587). |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | No | SMTP credentials. |
| `EMAIL_USE_TLS` | No | `1` (default). |
| `DEFAULT_FROM_EMAIL` | No | Sending address, e.g. `SignSeen <hello@example.com>`. The app default names the hosted service; set your own. |
| `STRIPE_SECRET_KEY` / `STRIPE_PUBLISHABLE_KEY` / `STRIPE_PRICE_ID_MONTHLY` / `STRIPE_PRICE_ID_ANNUAL` / `STRIPE_WEBHOOK_SECRET` | No | Leave blank to run free-tier only. For premium: live keys and one Price ID per plan; register the webhook endpoint `https://<api-app>.fly.dev/api/billing/webhook/`. |
| `GOOGLE_OAUTH_CLIENT_ID` | No | Same Google OAuth client ID as `NEXT_PUBLIC_GOOGLE_CLIENT_ID` on the web app. Leave unset for password-only sign-in. |

Redis is provisioned with flyctl (Upstash databases are created
and managed through the CLI only):

```bash
fly redis create        # pick a name, region, and plan when prompted
fly redis status <name> # copy the connection string
fly secrets set REDIS_URL=<connection-string> -a signseen-api
```

Use the same region as the API app: Upstash routes to the nearest
replica, and a single-region deploy should keep the database in
that region. Upstash Redis is a partner extension, so it needs a
Pay As You Go organization (see Costs); the app runs without it on
the per-process cache fallback.

Web app (`signseen-web`):

| Variable | Required | Value |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | Yes | `https://<api-app>.fly.dev`. A **build argument**, not a secret: set it in `[build.args]` in `frontend/fly.toml` or pass `--build-arg` on the deploy command. Secrets and runtime variables are not visible to the build. This is the only variable the frontend needs to work. |
| `NEXT_PUBLIC_GOOGLE_CLIENT_ID` | No | Same Google OAuth client ID as `GOOGLE_OAUTH_CLIENT_ID` on the API. Also a build argument. Leave unset for password-only sign-in; with no client ID the Google button is not offered. |
| `NEXT_PUBLIC_GHL_CHAT_WIDGET_ID` | No | GoHighLevel support-chat widget ID. Also a build argument. Leave unset for no chat widget. |

The scheduled machines in section 6 run the API app's image, so
they get the API app's secrets - including `DJANGO_SECRET_KEY`, so
stored webhook and two-step secrets decrypt identically. They do
not serve HTTP, so they set no allowed-hosts, CORS, or proxy
variables.

## 5. First-deploy order and verification

1. Create the Managed Postgres cluster and attach it to the API
   app (section 2). The release command runs migrations before
   the first deploy, and it needs `DATABASE_URL` to exist.
2. Create the media volume and set `DJANGO_SECRET_KEY` on the API
   app.
3. Deploy the API app. Confirm it answers at
   `https://<api-app>.fly.dev/api/health/`.
4. Deploy the web app with the API URL as a build argument
   (section 2). `NEXT_PUBLIC_*` values are baked into the built
   site, so the first build - which ran before the API app existed
   if you launched both apps together - bakes in the
   `http://localhost:8000` fallback and every API call fails.
   Deploying the web app after the API app exists builds it with
   the real API URL. Changing a `NEXT_PUBLIC_*` value later needs
   a redeploy to take effect, same as on Vercel.
5. Create the scheduled machines (section 6).
6. Verify it works:
   1. Open the web URL - the home page loads.
   2. Sign up for a free account, then sign in again.
   3. Upload a document and place a field - the draft saves.
   4. Send it to a second email you control and complete the signing
      ceremony, including the witness photo if required.
   5. Check the sealed PDF downloads and the public verify page
      accepts it.
   6. If you configured SMTP, confirm the signer received the signed
      copy by email.
   7. Check the scheduled machines have run (`fly machine list -a
      signseen-api` shows each machine's last start).

## 6. Daily jobs

Fly.io has no cron service. Its scheduled machines start on a
fuzzy `hourly`, `daily`, `weekly`, or `monthly` cycle counted from
when the machine was created - not at a clock time you pick. So the
five jobs cannot keep their self-hosting times (03:15, 03:30,
03:45), and the every-minute job has no scheduled-machine
equivalent at all. What the schedule below loses in precision it
keeps in effect: every job still runs, just roughly once a day (or
once an hour).

From `backend/` (the `.` builds the machine from the backend
Dockerfile, and the machine gets the API app's secrets):

```bash
fly machine run . python manage.py cleanup_expired --schedule daily --app signseen-api --region ord
fly machine run . python manage.py send_expiry_alerts --schedule daily --app signseen-api --region ord
fly machine run . python manage.py send_signing_reminders --schedule hourly --app signseen-api --region ord
fly machine run . python manage.py enforce_billing_lifecycle --schedule daily --app signseen-api --region ord
fly machine run . python manage.py process_webhook_retries --schedule hourly --app signseen-api --region ord
```

| Job | Schedule | What changes on Fly.io |
|---|---|---|
| `cleanup-expired` | Daily | Runs roughly once a day, not at 03:15. |
| `send-expiry-alerts` | Daily | Runs roughly once a day, not at 03:30. |
| `send-signing-reminders` | Hourly | Runs roughly once an hour, not on the hour. |
| `enforce-billing-lifecycle` | Daily | Runs roughly once a day, not at 03:45. |
| `process-webhook-retries` | Hourly | **The limit:** the self-hosting schedule is every minute, and Fly.io's shortest cycle is hourly. A failed delivery still retries - the command attempts every delivery whose next attempt is due - but its first retry waits up to an hour instead of a minute (the backoff is 1m, 5m, 15m, 1h, 6h). Webhook deliveries arrive late on Fly.io, not lost. |

`fly machine run` starts the machine once when it is created,
then again on its schedule. The commands are idempotent, so the
extra first run is harmless.

One Fly.io limit shapes these jobs the same way it shapes
Railway's: a volume mounts to one machine only, so the scheduled
machines cannot mount the media volume. The database half of every
job runs correctly from a scheduled machine. The two jobs that also
delete files - `cleanup-expired` (stale drafts) and
`enforce-billing-lifecycle` (purged accounts) - have their file
deletes silently no-op there: Django's file storage ignores a
missing file on delete, the database row is gone, and the file
stays orphaned on the API volume. The account's quota is freed (it
is computed from database rows), but the bytes stay on disk until
removed by hand, so watch volume usage. To run either command
where the files are, open a shell in the API machine
(`fly ssh console -a signseen-api -- python manage.py
cleanup_expired`).

A scheduled machine keeps the image it was created from; `fly
deploy` only updates the app's process-group machines, so after an
API redeploy, destroy and re-create the scheduled machines
(`fly machine destroy <id> -a signseen-api`, then the commands
above) so the jobs run the new code.

## Limits

- **No Deploy button.** Fly.io has no template system, so there
  is no button URL to add to the README. The one-click path is the
  dashboard Launch UI in section 1, which deploys from the
  repo's `fly.toml` files. Do not invent a button link.
- **Free plan fits the apps, not the whole stack.** The Free plan
  allows up to 3 machines and includes $5 of usage a month (card
  required). The stack needs at least 2 always-on machines plus
  the 4 scheduled job machines, and costs about $15 a month at
  the sizes in this guide (see Costs), so the full stack with jobs
  runs on Pay As You Go. A bare API + web pair with no jobs and no
  Redis still costs more than the $5 credit.
- **Two machines by default.** `fly deploy` creates two machines
  per app unless `--ha=false` is passed. Two API machines cannot
  share one volume, and two web machines double the compute bill.
  Always deploy with `--ha=false`.
- **Managed Postgres Developer pauses.** The Developer plan pauses
  after 15 minutes without a client and resumes on the next
  connection, so the first request after idle waits for the
  cluster to wake. It also caps at 20 concurrent connections and
  has no connection pooling, no point-in-time restore, and no read
  replicas. Two gunicorn workers stay inside the connection cap.
  The first always-on plan is Basic ($38 a month). Deleting the
  API app does not delete the cluster - a cleanup can leave a paid
  cluster running.
- **One machine per volume.** See section 6: the scheduled
  machines cannot see the media files.
- **No bundled SMTP.** See section 0: mail needs an external SMTP
  account, or signers receive no copies.
- **Upstash Redis needs Pay As You Go.** Redis is a partner
  extension, not a Fly.io resource. Without it the app runs on
  the per-process cache fallback.
- **No precise schedules.** See section 6: scheduled machines are
  fuzzy cycles, and the every-minute webhook job runs hourly.
- **Build-time variables.** See section 5 step 4: changing a
  `NEXT_PUBLIC_*` value needs a web redeploy, and secrets are not
  visible to the build - they must be build arguments.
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
- **Private networking is open inside the organization.** Any app
  in the same Fly.io organization can reach the API over the
  private network without going through the edge. Keep untrusted
  workloads out of the organization.

## Costs

Fly.io bills per second for running machines, plus provisioned
storage and egress, with no platform fee. The Free plan includes
$5 of usage a month for a personal organization (card required);
once usage passes $5 the organization moves to Pay As You Go and
keeps running.

At the sizes in this guide, at the cheapest-region rates
(Ashburn, Secaucus) from the pricing page. The configs default to
Chicago (`ord`); other regions cost more than the cheapest ones,
so confirm your region's rates at <https://fly.io/pricing>
before budgeting - the totals below are the floor, not a quote.

| Item | Cost |
|---|---|
| API machine, shared-cpu-1x with 1 GB RAM, always on | $6.70 / month |
| Web machine, shared-cpu-1x with 512 MB RAM, always on | $3.69 / month |
| Managed Postgres, Developer plan (storage included, up to 5 GB) | $4.00 / month |
| Media volume, 5 GB at $0.15 / GB | $0.75 / month |
| Scheduled job machines | Billed per second while running only - minutes a day |
| Upstash Redis, pay-as-you-go (optional) | $0.20 per 100k requests |
| Egress, North America and Europe | $0.02 / GB |
| **Total, always-on stack without Redis or egress** | **About $15.14 / month** |

The $5 Free credit covers the first $5; the rest is billed on Pay
As You Go. A dedicated IPv4 address is $2 a month if you want one;
every app gets a shared IPv4 and unlimited Anycast IPv6 free.
Volume snapshots are $0.08 per GB a month, with the first 10 GB
free each month.

Prices, allowances, and plan caps change; confirm the current
figures at <https://fly.io/pricing> before budgeting. (Checked
December 2026.)

## Troubleshooting

- **API answers 400 on every request:** `DJANGO_ALLOWED_HOSTS`
  does not name the API app's hostname. It must be
  `<api-app>.fly.dev` (or your custom domain) - the value in
  `backend/fly.toml` assumes the default app name.
- **Pages load but sign-in / dashboard calls fail, or calls go to
  `localhost:8000`:** `NEXT_PUBLIC_API_URL` was baked in before
  the API app existed. Redeploy the web app with `--build-arg
  NEXT_PUBLIC_API_URL=https://<api-app>.fly.dev` - editing a
  secret or an `[env]` value alone does not rebuild the site,
  because secrets and runtime variables are not visible to the
  build.
- **CORS errors in the browser console:** the web origin is not in
  the API's `CORS_ALLOWED_ORIGINS`. It is set in `backend/fly.toml`;
  if you renamed the web app, update it and redeploy the API app.
- **Emailed signing links point at localhost:** the API's
  `FRONTEND_URL` is still its default. It is set in
  `backend/fly.toml`; if you renamed the web app, update it and
  redeploy the API app.
- **Signers get no email:** SMTP is not configured on the API app -
  mail is only logged to the API console. Set `EMAIL_BACKEND` to
  the SMTP backend and `EMAIL_HOST` and friends as secrets on the
  API app (section 4).
- **First request after idle is slow:** the Managed Postgres
  Developer plan paused. See Limits - the cluster wakes on the
  next connection; upgrade to Basic for an always-on cluster.
- **Deploy fails with a volume error:** the volume does not exist
  in the app's region, or a second machine tried to mount it.
  Create it with `fly volumes create` (section 2) and always
  deploy with `--ha=false`.
- **Deploy created two machines:** see Limits. Scale back to one
  with `fly scale count 1 -a <app>` and use `--ha=false` on the
  next deploy.
- **Scheduled machine never runs:** check it with `fly machine
  list -a signseen-api` and `fly machine status <id> -a
  signseen-api`. A scheduled machine starts roughly on its cycle
  from creation, not at a clock time - a daily machine created at
  noon runs around noon. If you redeployed the API app, the
  scheduled machines still run the old image: destroy and
  re-create them (section 6).
- **Orphaned files fill the volume:** see section 6. The two
  file-deleting jobs cannot delete from a scheduled machine;
  reclaim by comparing the volume contents against the database,
  or run the command inside the API machine.
- **Build fails with a Dockerfile error:** the deploy ran from the
  wrong directory. The API deploys from `backend/`, the web app
  from `frontend/` - each `fly.toml` sits next to its Dockerfile.

## Fresh-account end-to-end test

Fresh-account end-to-end test: not yet run. Both `fly.toml` files
have been validated locally only (they parse as TOML, every key is
one the Fly.io configuration reference defines, the ports match
the Dockerfiles, the release command and healthcheck paths match
the app, and the volume mount matches `MEDIA_ROOT`). A full
click-through from a fresh Fly.io account - Launch UI or CLI
deploy, plus the section 5 verification - is still an owner step,
as is confirming the Launch UI accepts the config paths in
section 1.
