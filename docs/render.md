# Deploy the full stack to Render

Render hosts the whole stack in one Blueprint: the Django API,
the Next.js web app, Postgres, Render Key Value (Redis-compatible),
a media disk, and the five daily lifecycle jobs as cron jobs. The
configuration lives in `render.yaml` at the repo root (a Render
Blueprint) - it is the single source for the deployment, applied
from the Render dashboard.

This is the full-stack counterpart to
[docs/vercel.md](vercel.md), which hosts the web app only and needs
an already-running API. On Render there is no separate API host to
provision first: the button (or the dashboard Blueprint flow)
creates the API, the database, the cache, and the storage together.

## 0. What gets provisioned

| Resource | What it is | Where it lives |
|---|---|---|
| `signseen-api` | Django API behind gunicorn (2 workers). Migrations run as a pre-deploy command, so a failed migration stops the deploy. Healthcheck: `/api/health/`. | Render web service, `backend/` |
| `signseen-web` | Next.js web app, production build. Healthcheck: `/`. | Render web service, `frontend/` |
| `signseen-db` | Render-managed Postgres. The API reads it as `DATABASE_URL`; the frontend never talks to it. | Render database |
| `signseen-cache` | Render Key Value (Redis-compatible). Shared cache for the verify rate limiter and the login-failure counter; without it the API falls back to a per-process cache. | Render Key Value instance |
| `signseen-media` | 5 GB persistent disk, mounted at `/app/media` on `signseen-api` (MEDIA_ROOT). Uploaded documents, evidence photos, and sealed PDFs live here. Free accounts are capped at 100 MB total storage, premium at 5 GB (enforced by the API). Documents are capped at 25 MB each. | Render persistent disk |
| Cron jobs | `cleanup-expired`, `send-expiry-alerts`, `send-signing-reminders`, `enforce-billing-lifecycle`, `process-webhook-retries` - the same five jobs as [docs/self-hosting.md](self-hosting.md) section 4, on the same schedules. | Render cron jobs |

External services Render does NOT provide - provision these
first, or accept the stated fallback:

| Dependency | What to provision | If you skip it |
|---|---|---|
| Mail | An SMTP account (`EMAIL_HOST` and friends). Render has no bundled SMTP. | Mail is only logged to the API console and **signers receive no copies** (signed-copy delivery and password resets do not go out). |
| Stripe | Optional. A secret key, a publishable key, one Price ID per plan (monthly/annual), and a webhook signing secret. Register the webhook endpoint `https://<api-domain>/api/billing/webhook/` in the Stripe dashboard. | Billing endpoints answer 503 and the app runs free-tier only. |
| Google sign-in | Optional. One OAuth client ID, set as both `GOOGLE_OAUTH_CLIENT_ID` (API) and `NEXT_PUBLIC_GOOGLE_CLIENT_ID` (web). | Password-only sign-in; with no client ID the Google button is not offered. |
| Support chat | Optional. A GoHighLevel widget ID (`NEXT_PUBLIC_GHL_CHAT_WIDGET_ID`). | No chat widget. |

## 1. One-click deploy (button)

Click the Deploy button in the README, or use this link:

```markdown
[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/OriginDevIT/SignSeen)
```

A deployer then clicks the button, signs in or creates a Render
account, and Render reads `render.yaml` from the repository and
lists the resources it will create. Render prompts for every
`sync: false` value (section 4) - leave a prompt blank to accept
the stated fallback - then click Apply. Render generates the API
secret (`DJANGO_SECRET_KEY`) on first apply, provisions Postgres
and Key Value, and starts the services. The deployer still has to
do the first-deploy ordering in section 5 (the web app's first
build may bake in the wrong API URL) and set `EMAIL_BACKEND` to
the SMTP backend if mail is configured.

The button needs no code or published template: unlike Railway,
the URL is just the repository, and it starts working once
`render.yaml` is on the `main` branch. Until then it points at a
branch without the Blueprint and the deploy fails - use the
dashboard path in section 2 from a branch that has the file.

If you deploy from a fork instead of this repository, change
`OriginDevIT/SignSeen` to your fork in the button URL (and in
the dashboard flow below, pick your fork).

## 2. Deploy from the dashboard (Blueprint)

Prerequisites: a Render account. No CLI is needed; the dashboard
applies the Blueprint.

1. In the Render dashboard: **New -> Blueprint**, and pick this
   repository (or your fork). Render reads `render.yaml` at the
   repo root.
2. Review the resources Render lists (2 web services, 1 Key Value
   instance, 5 cron jobs, 1 Postgres database). Names, regions,
   and plans come from the file - the region is Ohio throughout,
   the closest Render region to the project's Chicago base.
3. Fill in the prompted `sync: false` values (section 4). Leave a
   prompt blank for the stated fallback.
4. Click **Apply**. Render creates the resources in dependency
   order and starts the first deploy.

To check the Blueprint before applying it, validate it locally
against Render's published schema (needs Python, PyYAML, and
jsonschema):

```bash
python3 -c "import yaml; yaml.safe_load(open('render.yaml'))"  # parses
python3 - <<'EOF'
import json, urllib.request, yaml, jsonschema
schema = json.load(urllib.request.urlopen("https://render.com/schema/render.yaml.json"))
jsonschema.validate(yaml.safe_load(open("render.yaml")), schema)
print("render.yaml is valid against the Render Blueprint schema")
EOF
```

The Render CLI also validates Blueprints (`render blueprints
validate`), if you have it installed.

## 3. Manual import (dashboard)

If you prefer the dashboard over the Blueprint:

1. Create two web services from this repository with the Docker
   runtime: `signseen-api` with Dockerfile path
   `./backend/Dockerfile` and Docker context `./backend`,
   `signseen-web` with Dockerfile path `./frontend/Dockerfile`
   and Docker context `./frontend`. Both build from their
   `Dockerfile`.
2. Add a Postgres database and a Key Value instance from
   Render's database menu.
3. Add a 5 GB disk to `signseen-api`, mounted at `/app/media`.
4. Copy the settings from `render.yaml` into each service by
   hand: the start commands, the pre-deploy migration on the API,
   the healthcheck paths, and the variables in section 4. Then
   add the five cron jobs from section 6 the same way.

The Blueprint path is the maintained one; the dashboard path
exists so a deployer can see exactly what the file declares.

## 4. Environment variables

Variables marked `sync: false` in `render.yaml` are prompted for
in the Render dashboard on first Blueprint creation and are never
stored in git. A blank value means the app default applies -
except `EMAIL_BACKEND`, which is a literal console backend in the
file for a reason given below. References (`fromDatabase`,
`fromService`) are resolved by Render on each Blueprint sync;
editing a shared value in the dashboard needs a re-sync before
the services that copy it pick it up.

API service (`signseen-api`):

| Variable | Required | Value |
|---|---|---|
| `DATABASE_URL` | Yes, automatic | Reference to the `signseen-db` database (private-network connection string). Set by the file; do not hand-edit. |
| `REDIS_URL` | Yes, automatic | Reference to the `signseen-cache` Key Value instance. Set by the file; do not hand-edit. |
| `DJANGO_SECRET_KEY` | Yes, automatic | Generated once on the first apply (`generateValue`). Set by the file; do not hand-edit. |
| `DJANGO_DEBUG` | Yes | `0`. Set by the file. |
| `DJANGO_ALLOWED_HOSTS` | Yes | `.onrender.com`. Set by the file. A leading dot matches the API's assigned hostname and the host the health checker uses. Add a custom domain here when you add one to the API service. |
| `DJANGO_BEHIND_TLS_PROXY` | Yes | `1`. Set by the file. TLS terminates at the Render edge. |
| `DJANGO_HSTS_SECONDS` | Yes | `31536000`. Set by the file. |
| `FRONTEND_URL` | Yes | `https://<web-domain>`, as a reference to the `signseen-web` service's public URL. Set by the file. The API builds signing, password-reset, and status links in emails from this value; left at its `http://localhost:3000` default, every emailed link points at localhost. |
| `CORS_ALLOWED_ORIGINS` | Yes | `https://<web-domain>`, as a reference to the `signseen-web` service. Set by the file. The API defaults to `http://localhost:3000,http://127.0.0.1:3000` only, so browsers block the frontend's calls until the web origin is listed. |
| `EMAIL_BACKEND` | No | `django.core.mail.backends.console.EmailBackend`, a literal in the file. It is a literal rather than a prompted value because a blank value would break mail sending outright (settings reads it with `os.environ.get`, which does not fall back on an empty string). To send real mail, set it to `django.core.mail.backends.smtp.EmailBackend` in the dashboard AND in `render.yaml` - a later Blueprint sync re-applies the literal - then set the `EMAIL_HOST` values below. |
| `EMAIL_HOST` | No | SMTP host. Unset means no mail goes out. |
| `EMAIL_PORT` | No | SMTP port. Unset means the app default, 587. |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | No | SMTP credentials. |
| `EMAIL_USE_TLS` | No | `1`. Set by the file. |
| `DEFAULT_FROM_EMAIL` | No | Sending address, e.g. `SignSeen <hello@example.com>`. Unset means the app default, which names the hosted service; set your own. |
| `STRIPE_SECRET_KEY` / `STRIPE_PUBLISHABLE_KEY` / `STRIPE_PRICE_ID_MONTHLY` / `STRIPE_PRICE_ID_ANNUAL` / `STRIPE_WEBHOOK_SECRET` | No | Leave blank to run free-tier only. For premium: live keys and one Price ID per plan; register the webhook endpoint `https://<api-domain>/api/billing/webhook/`. |
| `GOOGLE_OAUTH_CLIENT_ID` | No | Same Google OAuth client ID as `NEXT_PUBLIC_GOOGLE_CLIENT_ID` on `web`. Leave unset for password-only sign-in. |

Web service (`signseen-web`):

| Variable | Required | Value |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | Yes | `https://<api-domain>`, as a reference to the `signseen-api` service's public URL. Set by the file. This is the only variable the frontend needs to work. It is a build-time value: Render injects the service's environment variables as Docker build arguments, and the frontend `Dockerfile` declares `ARG NEXT_PUBLIC_API_URL`, so the built site calls the real API. See section 5 for the first-build ordering trap. |
| `NEXT_PUBLIC_GOOGLE_CLIENT_ID` | No | Same Google OAuth client ID as `GOOGLE_OAUTH_CLIENT_ID` on `api`. Leave unset for password-only sign-in; with no client ID the Google button is not offered. |
| `NEXT_PUBLIC_GHL_CHAT_WIDGET_ID` | No | GoHighLevel support-chat widget ID. Leave unset for no chat widget. |

The five cron jobs share the API's environment (database, cache,
secret key, mail, billing, `FRONTEND_URL`) by reference - they
copy the API service's values with `fromService`, so a value set
once on the API reaches the jobs too, including the API's
`DJANGO_SECRET_KEY`, so stored webhook and two-step secrets
decrypt identically. They do not serve HTTP, so they set no
allowed-hosts, CORS, or proxy variables. The two-step and webhook
encryption keys are deliberately unset everywhere: when unset,
both are derived from `DJANGO_SECRET_KEY`, which the jobs copy
from the API.

## 5. First-deploy order and verification

1. Apply the Blueprint (section 1 or 2).
2. Wait for the first deploy. The API deploys first in effect:
   migrations run as its pre-deploy command, and its public URL
   is assigned when the service is created.
3. Check the web service's build. `NEXT_PUBLIC_*` values are
   baked into the built site, so a first build that ran before
   the API's public URL existed bakes in the `http://localhost:8000`
   fallback and every API call fails. If the built site calls the
   wrong URL, redeploy the web service with **Manual Deploy ->
   Clear build cache & deploy** after the API exists - the
   rebuild picks up the resolved reference. Changing a
   `NEXT_PUBLIC_*` variable later needs a redeploy to take effect,
   same as on Vercel.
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
   7. Check the cron jobs have run on schedule (Render shows the
      last run per cron job).

## 6. Daily jobs

| Job | Schedule (UTC) | Command |
|---|---|---|
| `cleanup-expired` | 03:15 daily | `python manage.py cleanup_expired` |
| `send-expiry-alerts` | 03:30 daily | `python manage.py send_expiry_alerts` |
| `send-signing-reminders` | Hourly | `python manage.py send_signing_reminders` |
| `enforce-billing-lifecycle` | 03:45 daily | `python manage.py enforce_billing_lifecycle` |
| `process-webhook-retries` | Every minute | `python manage.py process_webhook_retries` |

Unlike Fly.io and DigitalOcean, Render cron jobs take exact
five-field cron expressions, so all five jobs keep their
self-hosting schedules from [docs/self-hosting.md](self-hosting.md)
section 4 - including the every-minute webhook job.

One Render limit shapes these jobs the same way it shapes
Railway's: a disk attaches to one service only, so the cron
containers cannot mount the media disk. The database half of
every job runs correctly from a cron container. The two jobs that
also delete files - `cleanup-expired` (stale drafts) and
`enforce-billing-lifecycle` (purged accounts) - have their file
deletes silently no-op there: Django's file storage ignores a
missing file on delete, the database row is gone, and the file
stays orphaned on the API disk. The account's quota is freed (it
is computed from database rows), but the bytes stay on disk until
removed by hand, so watch disk usage. To run either command where
the files are, open a shell in the API service (dashboard:
Shell) and run the command there.

## Limits

- **Free Postgres expires.** The free database lives 30 days
  from creation, with a 14-day grace period to upgrade before
  Render deletes it and all its data. It has no backups, 1 GB of
  storage, and one free database is allowed per workspace. It is
  a trial clock, not a home: upgrade to the `0.1c-256mb` plan
  ($6/month) for a database that does not expire.
- **Free Key Value does not persist.** The free instance holds
  25 MB with no persistence: its data is lost on restart, and
  lost again if you upgrade it to a paid plan. That is acceptable
  here - it only holds rate-limiter and login-failure counters,
  which rebuild on demand - but do not treat it as storage.
- **Free web service spins down.** The web service is on the
  free plan: it spins down after 15 minutes without traffic and
  takes about a minute to wake on the next request. The API is
  on the smallest paid plan, so signing links and webhook
  deliveries are not stalled by a cold start. Move the web
  service to `0.5c-512mb` ($7/month) for an always-on site.
  Render says not to use free instances for production.
- **No disk on free services.** The media disk is why the API
  runs on a paid plan: a free web service cannot attach a disk,
  so a free-tier API would lose every uploaded document on
  redeploy, restart, or spin-down.
- **Disk disables zero-downtime deploys.** Attaching the disk
  turns off zero-downtime deploys for the API service, and a
  disk can only grow, never shrink.
- **No bundled SMTP.** See section 0: mail needs an external
  SMTP account, or signers receive no copies. The API runs on a
  paid plan, so the free tier's block on outbound SMTP ports
  (25, 465, 587) does not apply to it.
- **Build-time variables.** See section 5 step 3: changing a
  `NEXT_PUBLIC_*` variable needs a web redeploy, and the first
  build may bake in the wrong API URL.
- **One service per disk.** See section 6: the cron containers
  cannot see the media files.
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
- **Private networking is open inside the workspace.** Any service
  in the same Render workspace can reach the API and the cache over
  the private network without going through the edge. The Key
  Value instance blocks all public connections (`ipAllowList: []`)
  and the database and cache connection strings in the Blueprint
  are the private-network ones. Keep untrusted workloads out of
  the workspace.
- **Preview environments are off.** The Blueprint sets no
  `previews` block, so a pull request does not spin up a copy of
  the stack (with fresh, empty databases) and its own bill.
  `sync: false` values are not copied into preview environments
  in any case.
- **Auto-deploy is off.** The Blueprint sets
  `autoDeployTrigger: off` on the web services and cron jobs:
  the button points at this repository, so every push would
  otherwise redeploy every copy of the stack. Deploy from the
  dashboard (Manual Deploy) or re-sync the Blueprint.

## Costs

Render bills a workspace plan fee plus compute per service; the
Hobby workspace plan is $0 a month and covers what this Blueprint
needs (one seat, 25 services, 5 GB of bandwidth included, 500
build pipeline minutes a month). Compute is billed per service,
prorated by the second.

| Item | Cost |
|---|---|
| API service, `0.5c-512mb` (0.5 CPU, 512 MB), always on | $7 / month |
| Web service, free (0.1 CPU, 512 MB) | $0 / month |
| Postgres, free (256 MB, 1 GB storage) | $0 / month for 30 days, then $6 / month on `0.1c-256mb` |
| Key Value, free (25 MB, no persistence) | $0 / month, then $10 / month on `256mb` |
| Media disk, 5 GB at $0.25 / GB | $1.25 / month |
| Cron jobs (5), billed per minute of runtime | $1 / month minimum each, about $5 / month |
| **Total at the Blueprint's plans** | **About $13.25 / month while the database and cache are free; about $29.25 / month once both move to paid plans** |

An always-on web service adds $7 a month (web on
`0.5c-512mb`), for about $36.25 a month with paid database and
cache. Bandwidth over the Hobby plan's 5 GB costs $0.15 / GB.
The free web service draws on the workspace's 750 free instance
hours a month; spun-down time does not spend them.

Prices, allowances, and plan caps change; confirm the current
figures at <https://render.com/pricing> before budgeting. (Checked
December 2026.)

## Troubleshooting

- **Deploy marked failed but the app runs:** the healthcheck
  answered 400. `DJANGO_ALLOWED_HOSTS` must cover the hostname
  the checker uses - it is `.onrender.com` in `render.yaml`; if
  you added a custom domain to the API service without adding it
  to the list, add it. Check the API logs for `DisallowedHost`.
- **Pages load but sign-in / dashboard calls fail, or calls go to
  `localhost:8000`:** `NEXT_PUBLIC_API_URL` was baked in before
  the API URL existed. Redeploy the web service with Manual
  Deploy -> Clear build cache & deploy after the API exists -
  editing the variable alone does not rebuild the site.
- **CORS errors in the browser console:** the web origin is not in
  the API's `CORS_ALLOWED_ORIGINS`. It is set by reference in
  `render.yaml`; if you changed the web domain by hand, update
  the reference and redeploy the API.
- **Emailed signing links point at localhost:** the API's
  `FRONTEND_URL` is still its default. It is set by reference in
  `render.yaml`; if you changed the web domain by hand, update
  the reference and re-sync the Blueprint.
- **Signers get no email:** SMTP is not configured on the API -
  mail is only logged to the API console. Set `EMAIL_BACKEND` to
  the SMTP backend (in the dashboard and in `render.yaml`, see
  section 4) and `EMAIL_HOST` and friends on the API service.
  The mail cron jobs copy those values from the API, so set them
  once; re-sync the Blueprint after editing a shared value.
- **API answers 400 on every request after adding a custom
  domain:** the domain is not in `DJANGO_ALLOWED_HOSTS`. Add it
  to the value in `render.yaml` and re-sync.
- **Build fails with a Dockerfile error:** the service's Docker
  context is wrong. `signseen-api` must build from `./backend`,
  `signseen-web` from `./frontend`; the Dockerfiles live in
  those directories.
- **Cron job never runs:** check its schedule in `render.yaml`
  and its last run in the dashboard. Cron jobs run their start
  command and exit; a non-zero exit is a failed run.
- **Orphaned files fill the disk:** see section 6. The two
  file-deleting jobs cannot delete from a cron container; reclaim
  by comparing the disk contents against the database, or run the
  command inside the API service.
- **Database is gone after a month:** the free Postgres expired
  (30 days plus a 14-day grace period). See Limits - upgrade to
  the paid plan before expiry, or export first with `pg_dump`.

## Fresh-account end-to-end test

Fresh-account end-to-end test: not yet run. The Blueprint has
been validated locally only (it parses as YAML, validates with 0
errors against Render's published Blueprint JSON schema at
<https://render.com/schema/render.yaml.json>, every
`fromDatabase` / `fromService` reference resolves to a resource
in the file, the five cron schedules are the self-hosting
schedules, the disk mount matches `MEDIA_ROOT` (`/app/media`),
the API start command binds `$PORT`, and the healthcheck paths
match the app - `/api/health/` on the API, `/` on the web). A
full click-through from a fresh Render account - button deploy
or dashboard Blueprint apply, plus the section 5 verification -
is still an owner step, as is confirming the first web build
picks up the API's public URL (section 5 step 3).
