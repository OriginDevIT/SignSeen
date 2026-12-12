# Deploy the full stack to GCP

Google Cloud hosts the whole stack as Terraform-managed resources:
the Django API and the Next.js web app as Cloud Run services, a
Postgres database on Cloud SQL, a Cloud Storage bucket mounted on
the API tasks as the media volume, and the five daily lifecycle
jobs as Cloud Run Jobs triggered by Cloud Scheduler. The
configuration lives in `gcp/main.tf`; `gcp/deploy.sh` is the
one-command path that builds and pushes the images in the right
order and applies it (see section 1).

This is the full-stack counterpart to
[docs/vercel.md](vercel.md), which hosts the web app only and needs
an already-running API. On GCP there is no separate API host to
provision first: the template creates the API, the web app, the
database, the storage, and the jobs together.

Read the Limits section before deploying. Two limits shape this
path most: the Cloud SQL instance has a public IP with password
auth (see section 0), and there is no Deploy button that provisions
the whole stack in one click (see section 1) - the one-command
script is the one-click path, and the two buttons GCP offers do not
cover a full stack. Documents do survive redeploys here: they live
in the Cloud Storage bucket, not on a container's disk.

## 0. What gets provisioned

| Resource | What it is | Where it lives |
|---|---|---|
| `signseen-api` | Django API behind gunicorn (2 workers). Startup probe: `/api/health/` on port 8080. | Cloud Run service, `backend/` image |
| `signseen-web` | Next.js web app, production build. Startup probe: `/` on port 3000. | Cloud Run service, `frontend/` image |
| `signseen-db` | Postgres 16 on Cloud SQL, `db-f1-micro`, 10 GB SSD, daily backups. | Cloud SQL, public IPv4, password auth |
| `signseen-media` bucket | Cloud Storage bucket mounted at `/app/media` (`MEDIA_ROOT`) on the API tasks and on the jobs. Documents survive redeploys and restarts. | Cloud Storage, `<project>-signseen-media` |
| Scheduled jobs | `cleanup-expired`, `send-expiry-alerts`, `send-signing-reminders`, `enforce-billing-lifecycle`, `process-webhook-retries` - the same five jobs as [docs/self-hosting.md](self-hosting.md) section 4, on the same schedules. | Cloud Run Jobs, triggered by Cloud Scheduler through the Cloud Run Admin API (`:run`) |
| `signseen-migrate` | One-off migrations job (`python manage.py migrate`). Run by hand after the first deploy; not scheduled. | Cloud Run Job |
| `signseen` repository | Artifact Registry Docker repository the two images are pushed to. | Artifact Registry |
| Secrets | `signseen-database-url` and `signseen-django-secret-key`, injected into containers by reference. | Secret Manager |

The two services have separate public URLs (both `*.run.app`,
both with managed TLS). The browser therefore calls the API on a
different origin from the web app, and the API builds links and
allows CORS from the web service's URL. There is no shared ingress
in this template: putting a load balancer in front of both services
would add about $18 a month for the balancer alone, and the split
origin works - it is the same shape as the Vercel path, where the
web app also calls an API on another origin.

External services GCP does NOT provide in this stack - provision
these first, or accept the stated fallback:

| Dependency | What to provision | If you skip it |
|---|---|---|
| Mail | An SMTP account (any provider). Set `email_backend` to the SMTP backend and fill in `email_host` and friends. | Mail is only logged to the API console and **signers receive no copies** (signed-copy delivery and password resets do not go out). GCP has no native SMTP service. |
| Storage | Nothing to provision: the template creates the Cloud Storage bucket and mounts it on the API tasks and the jobs. | Nothing - this path is one of the two one-click paths where documents survive a redeploy (the other is AWS). |
| Cache | Optional. A Memorystore Redis instance, or any Redis endpoint, set as `redis_url`. | Shared cache for the verify rate limiter and the login-failure counter; without it the API falls back to a per-process cache, so the two gunicorn workers count separately. Memorystore's smallest tier costs more than this whole stack, so it is off by default. |
| Stripe | Optional. A secret key, a publishable key, one Price ID per plan (monthly/annual), and a webhook signing secret. Register the webhook endpoint `https://<web-url>/api/billing/webhook/` in the Stripe dashboard. | Billing endpoints answer 503 and the app runs free-tier only. |
| Google sign-in | Optional. One OAuth client ID, set as both `google_oauth_client_id` (Terraform variable) and `NEXT_PUBLIC_GOOGLE_CLIENT_ID` (web image build argument). | Password-only sign-in; with no client ID the Google button is not offered. |
| TLS / custom domain | Nothing to provision: both `*.run.app` URLs already serve HTTPS with managed certificates. | Nothing. A custom domain is optional (Cloud Run domain mapping in the console); if you add one, rebuild the web image with `NEXT_PUBLIC_API_URL=https://<domain>` and re-apply with `web_url=https://<domain>`. |

## 1. One-click deploy (the deploy script)

Prerequisites: a GCP account with billing enabled (new accounts
get $300 in free trial credit), and a GCP project. The script runs
from a checkout of this repository - on your own machine with
Terraform, the `gcloud` CLI, and Docker installed, or in Cloud
Shell, which has all three. Clone the repository first:

```bash
git clone https://github.com/OriginDevIT/SignSeen.git
cd SignSeen
bash gcp/deploy.sh <project-id> [region]
```

The region defaults to `us-central1`. The script prompts for the
two values it cannot generate for you - the database password
(letters and numbers only; it is embedded in `DATABASE_URL`) and
the Django secret key (generate one first: `python3 -c "import
secrets; print(secrets.token_urlsafe(50))"`) - or reads them from
`SIGNSEEN_DB_PASSWORD` and `SIGNSEEN_DJANGO_SECRET_KEY` when set.
Optional values (SMTP, Stripe, Google sign-in, Redis) are read
from the environment when set - see section 4 for the variable
names - or left blank to take the app defaults.

The script applies the template twice, and that is unavoidable,
not an oversight: the web image cannot be built until the API
service has a URL (its `NEXT_PUBLIC_API_URL` is baked into the
built site), and the API service cannot know the web URL until the
web service exists. On the first apply the web service is created
with Google's public hello image (`us-docker.pkg.dev/cloudrun/container/hello`)
as a stand-in, so the service is created healthy and gets its URL;
the script verifies that image with a `docker pull` before using
it. The second apply swaps in the real web image and passes the
real web URL, so the API builds links and allows CORS from the web
origin. The script then runs migrations as the `signseen-migrate`
job and prints both service URLs. The whole run takes about 15
minutes; Cloud SQL is the slow part.

There is no Deploy button in this repository, and neither of the
buttons GCP offers provisions this stack:

- **Cloud Run Button** (`deploy.cloud.run`) deploys exactly one
  service from one Dockerfile, with an `app.json` for its
  environment variables. It cannot create a Cloud SQL database,
  a storage bucket, scheduled jobs, or a second service, so it
  cannot deploy SignSeen's full stack. No button is shipped.
- **Open in Cloud Shell** opens the repository in Cloud Shell,
  but Google's own documentation for it
  (<https://docs.cloud.google.com/shell/docs/open-in-cloud-shell>)
  states that only allow-listed repos owned by Google open in the
  default Cloud Shell environment with access to the user's
  credentials - every other repo opens in a temporary environment
  without access to them. A deploy script run from that button
  would have no credentials to deploy with. Open Cloud Shell
  yourself (it has your credentials) and run the script there
  instead. No button is shipped.

Terraform is the template mechanism on GCP: Google ended support
for Deployment Manager on 31 March 2026, and it is switched off
after 30 June 2027, so no Deployment Manager template is shipped
here. If you deploy from a fork instead of this repository, the
template itself does not name the repository anywhere - the images
are built from your checkout by the script, so a fork needs no
template change.

## 2. Deploy by hand (Terraform CLI)

Prerequisites: a GCP account with billing enabled, a GCP project,
Terraform (>= 1.5), the `gcloud` CLI, and Docker.

```bash
git clone https://github.com/OriginDevIT/SignSeen.git
cd SignSeen
gcloud config set project <project-id>
gcloud services enable run.googleapis.com sqladmin.googleapis.com \
  cloudscheduler.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com storage.googleapis.com

cd gcp
terraform init
```

The hand path follows the same order as the script (section 1).
First apply only the Artifact Registry repository, so there is
somewhere to push the images into:

```bash
terraform apply -target=google_artifact_registry_repository.containers \
  -var project_id=<project-id> -var region=us-central1 \
  -var db_password=<letters-and-numbers-only> \
  -var django_secret_key=<generated-secret>
```

Then build and push the API image (section 3), apply the full
template with the stand-in web image, build and push the real web
image with the API URL from the apply output, and apply the full
template again with the real web image and web URL:

```bash
# Full apply, first pass (stand-in web image, web_url empty).
terraform apply \
  -var project_id=<project-id> -var region=us-central1 \
  -var db_password=<letters-and-numbers-only> \
  -var django_secret_key=<generated-secret> \
  -var api_image=us-central1-docker.pkg.dev/<project-id>/signseen/api:latest \
  -var web_image=us-docker.pkg.dev/cloudrun/container/hello:latest \
  -var web_url=

# Build the web image with the API URL from the apply output, push
# it, then apply again with the real image and the real web URL.
terraform apply \
  -var project_id=<project-id> -var region=us-central1 \
  -var db_password=<letters-and-numbers-only> \
  -var django_secret_key=<generated-secret> \
  -var api_image=us-central1-docker.pkg.dev/<project-id>/signseen/api:latest \
  -var web_image=us-central1-docker.pkg.dev/<project-id>/signseen/web:latest \
  -var web_url=<web-service-url-from-the-first-apply>
```

To configure mail, Stripe, Google sign-in, or Redis at creation
time, pass the matching variables (section 4) - or re-apply later
with changed values. Validate the template locally before
applying (no account or credentials needed):

```bash
terraform fmt -check
terraform init -backend=false
terraform validate
```

`terraform validate` passes with no warnings. Terraform state
holds the database password and the Django secret key in plain
text: keep the state file private, never commit it (it is
git-ignored), and use a remote backend with encryption for a
shared deployment - see section 7.

## 3. Build and push the images, run migrations

The template creates the Artifact Registry repository but no
images. Build and push from the repository checkout:

```bash
# Log Docker in to Artifact Registry (once per session).
gcloud auth configure-docker us-central1-docker.pkg.dev --quiet

# API image: the backend Dockerfile builds it. No build arguments:
# the API takes all of its configuration as runtime environment.
docker build -t us-central1-docker.pkg.dev/<project-id>/signseen/api:latest backend
docker push us-central1-docker.pkg.dev/<project-id>/signseen/api:latest

# Web image: build it AFTER the API service exists, because
# NEXT_PUBLIC_API_URL must name the real API origin - the api_url
# Terraform output. NEXT_PUBLIC_* values are baked into the built
# site, so building before the API service exists bakes in the
# wrong origin and every API call fails. Add the two optional
# build arguments only if you provisioned those services, using
# the same Google OAuth client ID as google_oauth_client_id.
docker build \
  --build-arg NEXT_PUBLIC_API_URL=<api-service-url> \
  --build-arg NEXT_PUBLIC_GOOGLE_CLIENT_ID=<optional> \
  --build-arg NEXT_PUBLIC_GHL_CHAT_WIDGET_ID=<optional> \
  -t us-central1-docker.pkg.dev/<project-id>/signseen/web:latest frontend
docker push us-central1-docker.pkg.dev/<project-id>/signseen/web:latest
```

Then run migrations as a one-off Cloud Run Job execution:

```bash
gcloud run jobs execute signseen-migrate --region us-central1 --wait
```

Check the job execution's logs in Cloud Logging - it must exit 0
before the app is usable. Migrations are not run by the services:
the API container starts gunicorn directly, so a fresh database
has no tables until this job runs. The deploy script runs this
step for you.

## 4. Environment variables

Variables listed with a blank default mean the app default
applies. Variables the template omits also mean the app default
applies - they are omitted on purpose, not forgotten:

- `DJANGO_ALLOWED_HOSTS` is set by the template: `.run.app` on
  the API service, `localhost` on the jobs (which serve no HTTP).
  The app refuses to start with the wildcard host list when
  `DEBUG` is off; Cloud Run's startup probe needs no entry,
  because `/api/health/` answers without host validation. Add a
  custom domain to the API value when one is mapped.
- `TWO_STEP_ENCRYPTION_KEY` and `WEBHOOK_ENCRYPTION_KEY` are
  omitted: when unset, both are derived from
  `DJANGO_SECRET_KEY`, so the API service and the jobs decrypt
  identically. If you set one on the API service, set the same
  value on every job that uses it.
- `DJANGO_SECURE_COOKIES` is omitted: Cloud Run always serves
  HTTPS with managed TLS, so the app's default (secure cookies
  on whenever DEBUG is off) is already right. There is no
  plain-HTTP stack to flip it for, unlike the AWS path.
- `DJANGO_HSTS_SECONDS` is set to `31536000` unconditionally,
  for the same reason.

API service (from the Terraform variables; the database URL and
the secret key reach the container as Secret Manager references,
not plain values):

| Variable | Required | Value |
|---|---|---|
| `DATABASE_URL` | Yes, automatic | Built by the template from the Cloud SQL public IP and `db_password`: `postgres://signseen:<db-password>@<cloud-sql-ip>:5432/signseen`. Stored in Secret Manager. |
| `DJANGO_SECRET_KEY` | Yes | Generated once per deployment. Set it as a variable; the template cannot generate it, and the placeholder must be replaced before the first deploy. Stored in Secret Manager. |
| `DJANGO_DEBUG` | Yes | `0`. Set by the template. |
| `DJANGO_BEHIND_TLS_PROXY` | Yes | `1`. Set by the template. TLS terminates at the Google edge. |
| `DJANGO_HSTS_SECONDS` | Yes | `31536000`. Set by the template. |
| `FRONTEND_URL` | Yes | The web service URL (or `http://localhost:3000` on the first apply, before the web service exists). Set by the template from `web_url`. The API builds signing, password-reset, and status links in emails from this value; left at its default, every emailed link points at localhost. |
| `CORS_ALLOWED_ORIGINS` | Yes | Same value as `FRONTEND_URL`. Set by the template. The API defaults to `http://localhost:3000,http://127.0.0.1:3000` only, so browsers block the frontend's calls until the web origin is listed. |
| `EMAIL_BACKEND` | No | `django.core.mail.backends.console.EmailBackend` by default (mail is only logged). Set to `django.core.mail.backends.smtp.EmailBackend` when you configure real mail. |
| `EMAIL_HOST` | No | SMTP host. Unset means no mail goes out. |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | No | SMTP credentials. |
| `EMAIL_PORT` / `EMAIL_USE_TLS` | No | `587` / `1` by default; the right values for most providers. |
| `DEFAULT_FROM_EMAIL` | No | Sending address, e.g. `SignSeen <hello@example.com>`. The app default names the hosted service; set your own. |
| `STRIPE_SECRET_KEY` / `STRIPE_PUBLISHABLE_KEY` / `STRIPE_PRICE_ID_MONTHLY` / `STRIPE_PRICE_ID_ANNUAL` / `STRIPE_WEBHOOK_SECRET` | No | Leave blank to run free-tier only. For premium: live keys and one Price ID per plan; register the webhook endpoint `https://<web-url>/api/billing/webhook/`. |
| `GOOGLE_OAUTH_CLIENT_ID` | No | Same Google OAuth client ID as `NEXT_PUBLIC_GOOGLE_CLIENT_ID` in the web image build. Leave unset for password-only sign-in. |
| `REDIS_URL` | No | Connection string of a Memorystore or other Redis endpoint. Unset means the per-process cache fallback. |
| `PREMIUM_STORAGE_BYTES` | No | Premium storage cap in bytes. Empty means the app default (5 GB). |

Web service: the web service carries no runtime environment -
the only values the frontend needs are the `NEXT_PUBLIC_*`
build arguments from section 3, baked into the image at build
time:

| Build argument | Required | Value |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | Yes | The API service URL, with no path after it: the frontend calls `${API_BASE}/api/...` against the API service directly. |
| `NEXT_PUBLIC_GOOGLE_CLIENT_ID` | No | Same Google OAuth client ID as `GOOGLE_OAUTH_CLIENT_ID`. Also a build-time value. Leave unset for password-only sign-in; with no client ID the Google button is not offered. |
| `NEXT_PUBLIC_GHL_CHAT_WIDGET_ID` | No | GoHighLevel support-chat widget ID. Also a build-time value. Leave unset for no chat widget. |

The jobs run the API image, so they carry the API's database,
secret key, and mail settings - including `FRONTEND_URL`, because
the expiry-alert and reminder emails build their links from it.
They do not serve HTTP, so they set no CORS, proxy, or HSTS
variables. Migrations run as the one-off `signseen-migrate` job
(section 3).

## 5. First-deploy order and verification

1. Run the deploy script (section 1), or the hand path
   (sections 2-3). It takes about 15 minutes; Cloud SQL is the
   slow part.
2. The script runs the migrate job; on the hand path, run it
   yourself (`gcloud run jobs execute signseen-migrate --region
   us-central1 --wait`). The job must exit 0 - check its logs in
   Cloud Logging.
3. Verify it works:
   1. Open the web URL - the home page loads.
   2. Sign up for a free account, then sign in again.
   3. Upload a document and place a field - the draft saves.
   4. Send it to a second email you control and complete the
      signing ceremony, including the witness photo if required.
   5. Check the sealed PDF downloads and the public verify page
      accepts it.
   6. If you configured SMTP, confirm the signer received the
      signed copy by email.
   7. Check the scheduled jobs have run (Cloud Scheduler in the
      console, or the jobs' Cloud Logging entries).
4. If you add a custom domain later, map it to the web service in
   the console, re-apply with `web_url=https://<domain>`, and
   rebuild and push the web image with
   `NEXT_PUBLIC_API_URL=<api-service-url>` - the API URL does not
   change when the web origin changes, so the web image only
   needs a rebuild if the API origin itself changes. Changing a
   `NEXT_PUBLIC_*` value always needs a rebuild to take effect,
   same as on Vercel and DigitalOcean.

## 6. Daily jobs

| Job | Schedule (UTC) | Command |
|---|---|---|
| `cleanup-expired` | 03:15 daily | `python manage.py cleanup_expired` |
| `send-expiry-alerts` | 03:30 daily | `python manage.py send_expiry_alerts` |
| `send-signing-reminders` | Hourly | `python manage.py send_signing_reminders` |
| `enforce-billing-lifecycle` | 03:45 daily | `python manage.py enforce_billing_lifecycle` |
| `process-webhook-retries` | Every minute | `python manage.py process_webhook_retries` |

All five jobs keep their exact self-hosting schedules -
including the webhook job every minute, which DigitalOcean
cannot do (its shortest interval is 15 minutes). A failed
delivery still retries on the backoff (1m, 5m, 15m, 1h, 6h).

One GCP fact shapes these jobs differently from Railway's,
Fly.io's, and DigitalOcean's: a Cloud Run Job is a separate
execution from the API service, but every job mounts the same
Cloud Storage bucket at `/app/media`. The two jobs that also
delete files - `cleanup-expired` (stale drafts) and
`enforce-billing-lifecycle` (purged accounts) - actually delete
the files here instead of silently no-opping from a separate
container.

Cloud Run Jobs are billed only for the time they are running;
you are not billed while a job is idle between runs. Cloud
Scheduler's first 3 jobs each month are free per billing account;
the 5 jobs here cost about $0.20 a month after that.

## Limits

- **Public-IP database - the binding limit for real use.** The
  Cloud SQL instance has a public IPv4 address and password auth,
  and authorizes `0.0.0.0/0`, so anyone with the database password
  can reach the database port. Use a generated password, rotate it
  if it leaks, and do not reuse it anywhere else. The hardening
  option is the Cloud SQL Auth Proxy as a sidecar container in the
  API service, or a private IP behind a Serverless VPC Access
  connector - both are documented here, not built here, because
  the connector alone would cost more than this whole stack.
- **No Deploy button.** See section 1: the Cloud Run Button
  deploys one service only, and Open in Cloud Shell gives this
  repository no credentials. The one-click path is the deploy
  script.
- **Images are built and pushed by hand.** Unlike DigitalOcean,
  Railway, and Fly.io, GCP has no build-from-repo step in the
  template: the template creates the Artifact Registry repository,
  and the deployer (or the script) builds and pushes the two
  images. The services cannot be created until the API image is
  pushed.
- **Two applies on first deploy.** See section 1: the web image
  is built after the API service exists, and the API learns the
  web URL on the second apply. Between the two applies the API
  builds emailed links from its localhost default - do not send
  real signing requests until the second apply lands.
- **Build-time variables.** See section 5 step 4: changing a
  `NEXT_PUBLIC_*` value needs a web image rebuild and push, and a
  custom domain added later needs the same for the web origin.
- **Scale-to-zero cold starts.** Both services run with a
  minimum of 0 instances, so the first request after idle waits
  for a container to start (a few seconds, longer for the API -
  the LibreOffice/WeasyPrint image is large). Set a minimum
  instance count in `gcp/main.tf` if you would rather pay for a
  warm instance than wait.
- **One project per stack.** The service, job, database,
  bucket, and secret names are fixed (`signseen-api`,
  `signseen-web`, `signseen-db`); a second stack in the same
  project would collide on those names. Deploy to another project
  for a second stack. A second stack in the same region of
  another project is fine.
- **Single-zone database.** The `db-f1-micro` instance is
  single-zone with daily backups; it is not highly available, and
  shared-core types are not covered by the Cloud SQL SLA.
  Deleting the Terraform resources destroys the database - there
  is no snapshot-on-delete here, unlike AWS. Back up first
  (section 7).
- **Terraform state holds secrets.** The state file contains the
  database password and the Django secret key in plain text.
  Never commit it; use a remote backend with encryption for a
  shared deployment.
- **Cloud Storage FUSE is not fully POSIX.** The media mount
  uses Cloud Storage FUSE, which has no file locking and is not
  a fully POSIX-compliant file system. The app writes each
  document once and reads it back, which fits - but do not point
  another writer at the same bucket.
- **No bundled SMTP, no bundled cache.** See section 0: mail
  needs an external SMTP account (GCP has no native SMTP
  service); the cache needs a Redis endpoint, or the app runs on
  the per-process cache fallback.
- **`DJANGO_ALLOWED_HOSTS` is the Cloud Run suffix.** See
  section 4: add a custom domain to the API value when one is
  mapped.
- **One region.** The template is region-agnostic - deploy in
  the region you want - but the app runs in that one region;
  change regions by deploying a second stack, not by editing
  this one.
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

## Costs

GCP bills each resource separately. At the list prices below, the
always-on stack is about **$10 a month** in us-central1:

| Item | Cost |
|---|---|
| API service, 1 vCPU / 2 GB, scale-to-zero | Within the free tier at low traffic (180,000 vCPU-seconds, 360,000 GiB-seconds, and 2 million requests free per month per billing account); above that, $0.000024 per vCPU-second, $0.0000025 per GiB-second, $0.40 per million requests |
| Web service, 1 vCPU / 512 MB, scale-to-zero | Same free tier as the API (the tier is shared per billing account); above that, the same per-second rates |
| Cloud SQL Postgres `db-f1-micro`, single-zone | $7.67 / month |
| Cloud SQL storage, 10 GB SSD | $1.70 / month |
| Scheduled jobs (5) | First 3 free, then $0.10 per job per month - about $0.20 / month |
| Secret Manager, 2 secrets | About $0.12 / month |
| Cloud Storage media bucket + Artifact Registry | Usage-based, by the GB stored; a few GB of documents and two images cost a few cents a month at most |
| Cloud Run Jobs (migrate + 5 lifecycle jobs) | Billed per second while running only - minutes a day |
| Cloud Logging | Ingestion and storage by volume - small at this scale |
| **Total, always-on stack at low traffic** | **About $10 / month** |

Upgrades from there: a `db-g1-small` database is about $25.55 a
month instead of $7.67, a warm minimum instance on either service
bills for every second it exists, and a Memorystore cache is
priced separately (its smallest tier costs more than this whole
stack). New GCP accounts receive $300 in free trial credit that
can offset the first bills - check the current trial terms before
budgeting.

Prices, allowances, and plan caps change; confirm the current
figures at <https://cloud.google.com/run/pricing> and
<https://cloud.google.com/sql/pricing/> before budgeting. (Checked
December 2026.)

## 7. Backups, updating, deleting

Two things matter: the database and the media bucket (uploaded
documents, signed PDFs, witness photos). Cloud SQL takes daily
automated backups (enabled in the template); take a manual backup
before any risky change:

```bash
# Database (on-demand backup, then export if you want the file).
gcloud sql backups create --instance=signseen-db
gcloud sql export sql signseen-db gs://<any-bucket>/signseen-$(date +%F).sql \
  --database=signseen

# Media bucket (copies the whole bucket to your machine).
gcloud storage cp -r gs://<project-id>-signseen-media ./signseen-media-$(date +%F)
```

Keep backups off the project, and test a restore before you need
one: load the dump into a scratch Postgres and point a local stack
at it.

Updating: pull the repository, rebuild and push the images you
changed, and re-apply - or re-run the deploy script, which does
all three. Changing a `NEXT_PUBLIC_*` value needs a web image
rebuild (section 5 step 4). Changing a Terraform variable needs a
re-apply; changing the template needs `terraform apply` with the
same variables.

Deleting: `terraform destroy` removes every resource in the
template - including the database and the media bucket, with no
snapshot kept. Back up first. The destroy also deletes the two
Secret Manager secrets and the Artifact Registry images. Delete
the Terraform state file by hand afterwards if you will not
deploy again.

## Troubleshooting

- **Pages load but sign-in / dashboard calls fail, or calls go
  to the wrong origin:** `NEXT_PUBLIC_API_URL` is still the
  placeholder from the first build, or was built with the wrong
  origin. Rebuild the web image with
  `--build-arg NEXT_PUBLIC_API_URL=<api-service-url>`, push it,
  and re-apply - editing a runtime variable alone does not
  rebuild the site, because the value is baked into the image.
- **Calls go to `localhost:8000`:** the web build ran with no
  `NEXT_PUBLIC_API_URL` at all. Same fix as above; also check
  `frontend/Dockerfile` declares the `ARG` lines (without them
  the build argument never reaches `npm run build`).
- **Sign-in succeeds, then immediately signs out, or the
  dashboard redirects to sign-in:** the API is not setting
  secure cookies, or the browser is reaching it over HTTP. Both
  services serve HTTPS only; check you are opening the
  `*.run.app` URL (or your mapped domain over HTTPS), not an
  `http://` address.
- **CORS errors in the browser console:** the web origin is not
  in the API's `CORS_ALLOWED_ORIGINS`. It is the web URL in the
  template; if you changed the app's domain, re-apply with the
  new `web_url`.
- **Emailed signing links point at localhost:** the second apply
  has not landed yet, or `web_url` was left empty. Re-apply with
  the real web URL (section 2) - the first apply deliberately
  leaves `FRONTEND_URL` at its default.
- **Signers get no email:** SMTP is not configured - mail is only
  logged to the API console. Set `email_backend` to the SMTP
  backend and `email_host` and friends as Terraform variables
  and re-apply.
- **Migrate job fails:** the database is not up yet or
  `DATABASE_URL` is wrong. Check the job execution's logs in
  Cloud Logging; the Cloud SQL instance takes several minutes to
  become available after creation, so a migrate run started too
  early fails to connect. Wait for the instance to report
  `RUNNABLE` and run the job again.
- **Deploy fails with an image-pull error:** the images have not
  been pushed yet, or were pushed to the wrong repository. Push
  both images (section 3) and re-apply - the services cannot be
  created until the API image exists in Artifact Registry.
- **Apply fails on the stand-in web image:** the hello image
  could not be pulled. The script checks this with a `docker
  pull` before the apply; on the hand path, pull
  `us-docker.pkg.dev/cloudrun/container/hello:latest` yourself
  first and check the name is still current.
- **Scheduled job never runs:** check its schedule in
  `gcp/main.tf` and its last run in Cloud Scheduler. A run that
  exits non-zero is a failed run; check its logs in Cloud Logging
  for the management command's error. A job that fails with a
  permissions error is usually the scheduler service account:
  it needs `roles/run.developer` on the project (set in the
  template).
- **Sealed PDF download fails:** the file was in the Cloud
  Storage bucket, so a redeploy does not wipe it - check the API
  logs instead. If the file is genuinely gone, the bucket may
  have been deleted by hand; restore from backup (section 7).
- **Terraform apply fails with a quota error:** a fresh project
  has low Cloud SQL and Cloud Run quotas in some regions. Request
  a quota increase in the console, or deploy in `us-central1`.

## Fresh-account end-to-end test

Fresh-account end-to-end test: not yet run. The template has been
validated locally only (`terraform fmt -check` clean,
`terraform validate` passes with no warnings against the real
Google provider schema, and `bash -n` passes on the deploy
script; the ports match the Dockerfiles; the healthcheck paths
match the app; the job commands and schedules match
[docs/self-hosting.md](self-hosting.md) section 4 exactly,
including the webhook job every minute; the GCS mount point
matches `MEDIA_ROOT`; the environment table matches the settings
defaults). A full click-through from a fresh GCP account - project
creation, the deploy script, the migrate job, plus the section 5
verification - is still an owner step.
