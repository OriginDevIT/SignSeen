# Deploy the full stack to Azure

Azure hosts the whole stack as ARM-managed resources: the Django
API and the Next.js web app as Container Apps, a Postgres database
on Azure Database for PostgreSQL Flexible Server, a Storage
account with an Azure Files share mounted on the API tasks as the
media volume, and the five daily lifecycle jobs as Container Apps
Jobs on schedule. The configuration lives in
`azure/azuredeploy.json` (an ARM template); `azure/deploy.sh` is
the one-command path that builds and pushes the images in the
right order and deploys it twice (see section 1). There is also a
Deploy to Azure button, which deploys the template in one click
from the portal - it provisions the infrastructure, and the images
are built and swapped in afterwards (see section 1).

This is the full-stack counterpart to
[docs/vercel.md](vercel.md), which hosts the web app only and needs
an already-running API. On Azure there is no separate API host to
provision first: the template creates the API, the web app, the
database, the storage, and the jobs together.

Read the Limits section before deploying. Two limits shape this
path most: the database allows connections from Azure services
with password auth (see section 0), and the first deploy runs
placeholder images until the real ones are built (see section 1).
Documents do survive redeploys here: they live in the Azure Files
share, not on a container's disk.

## 0. What gets provisioned

| Resource | What it is | Where it lives |
|---|---|---|
| `signseen-api` | Django API behind gunicorn (2 workers). Startup probe: `/api/health/` on port 8080. | Container App, `backend/` image |
| `signseen-web` | Next.js web app, production build. Startup probe: `/` on port 3000. | Container App, `frontend/` image |
| `signseen-db-<suffix>` | Postgres 16 on Flexible Server, Burstable `Standard_B1ms`, 32 GB storage, 7-day backups. | Flexible Server, public access, password auth |
| `signseen-media` share | Azure Files share mounted at `/app/media` (`MEDIA_ROOT`) on the API tasks and on the jobs. Documents survive redeploys and restarts. | Storage account, `signseen-<suffix>` |
| Scheduled jobs | `cleanup-expired`, `send-expiry-alerts`, `send-signing-reminders`, `enforce-billing-lifecycle`, `process-webhook-retries` - the same five jobs as [docs/self-hosting.md](self-hosting.md) section 4, on the same schedules. | Container Apps Jobs, schedule triggers |
| `signseen-migrate` | One-off migrations job (`python manage.py migrate`). Run by hand after the first deploy; not scheduled. | Container Apps Job, manual trigger |
| `signseen-<suffix>` registry | Container Registry (Basic) the two images are pushed to. | Container Registry |
| Secrets | `database-url` and `django-secret-key`, injected into containers by reference. | Key Vault, `signseen-<suffix>` |
| `signseen-env` | Container Apps environment the apps and jobs share, with a Log Analytics workspace (`signseen-logs`, 30-day retention) for logs. | Container Apps environment |
| `signseen-runtime` | User-assigned managed identity the apps and jobs run as; it pulls images from the registry and reads the two secrets. | Managed Identity |

The `<suffix>` on the registry, storage account, Key Vault, and
database server names is a short hash of the resource group, so
those globally unique names do not collide between deployments.
The app, job, environment, and workspace names are fixed
(`signseen-api`, `signseen-web`, `signseen-env`): one stack per
resource group. Deploy a second stack in another resource group.

The two apps have separate public URLs (both
`*.azurecontainerapps.io`, both with managed TLS). The browser
therefore calls the API on a different origin from the web app,
and the API builds links and allows CORS from the web app's URL.
There is no shared ingress in this template: putting a Front Door
or Application Gateway in front of both apps would add a standing
monthly charge, and the split origin works - it is the same shape
as the Vercel path, where the web app also calls an API on another
origin.

External services Azure does NOT provide in this stack - provision
these first, or accept the stated fallback:

| Dependency | What to provision | If you skip it |
|---|---|---|
| Mail | An SMTP account (any provider). Set `emailBackend` to the SMTP backend and fill in `emailHost` and friends. Azure Communication Services Email is the Azure-native option, but it is a separate service this template does not provision. | Mail is only logged to the API console and **signers receive no copies** (signed-copy delivery and password resets do not go out). |
| Storage | Nothing to provision: the template creates the Storage account and the file share and mounts it on the API tasks and the jobs. | Nothing - this path is one of the three one-click paths where documents survive a redeploy (the others are AWS and GCP). |
| Cache | Optional. An Azure Cache for Redis instance, or any Redis endpoint, set as `redisUrl`. | Shared cache for the verify rate limiter and the login-failure counter; without it the API falls back to a per-process cache, so the two gunicorn workers count separately. |
| Stripe | Optional. A secret key, a publishable key, one Price ID per plan (monthly/annual), and a webhook signing secret. Register the webhook endpoint `https://<web-url>/api/billing/webhook/` in the Stripe dashboard. | Billing endpoints answer 503 and the app runs free-tier only. |
| Google sign-in | Optional. One OAuth client ID, set as both `googleOAuthClientId` (template parameter) and `NEXT_PUBLIC_GOOGLE_CLIENT_ID` (web image build argument). | Password-only sign-in; with no client ID the Google button is not offered. |
| TLS / custom domain | Nothing to provision: both `*.azurecontainerapps.io` URLs already serve HTTPS with managed certificates. | Nothing. A custom domain is optional (custom domain on the web app in the portal); if you add one, re-deploy with `webUrl=https://<domain>` and rebuild the web image with `NEXT_PUBLIC_API_URL=https://<api-url>` - the API URL does not change when the web origin changes, so the web image only needs a rebuild if the API origin itself changes. |

## 1. One-click deploy

There are two one-click paths: the Deploy to Azure button, and
the deploy script. Both deploy the same template; the button is
the click-first path and the script is the path that also builds
the images.

### The Deploy to Azure button

[![Deploy to Azure](https://aka.ms/deploytoazurebutton)](https://portal.azure.com/#create/Microsoft.Template/uri/https%3A%2F%2Fraw.githubusercontent.com%2FOriginDevIT%2FSignSeen%2Fmain%2Fazure%2Fazuredeploy.json)

Clicking it opens the template in the Azure portal, which prompts
for the parameters: the resource group and region, the database
password (letters and numbers only) and the Django secret key
(both required - generate the secret key first: `python3 -c
"import secrets; print(secrets.token_urlsafe(50))"`), and the
optional values from section 4. The image parameters default to
Microsoft's public `containerapps-helloworld` image, so the button
works with no image input.

The button deploys the template only: ARM templates have no
build-from-repo step, so the button cannot build the images. After
it finishes, the apps run the stand-in image and report unhealthy
(the stand-in does not answer the health probes), and the
every-minute webhook job fails its runs. That is expected, not a
broken deploy. Finish the install from a checkout with the steps
in section 3: build and push both images with `az acr build`
(the registry name is in the deployment outputs), deploy the
template again with the real image names and the real web URL, and
run the `signseen-migrate` job. The second deploy swaps in the
real images and the apps become healthy.

The button starts working once `azure/azuredeploy.json` is on the
`main` branch: it points at the raw file on `main`, and until the
template lands there (through the consolidation merge) the link
returns a 404. Until then, use the deploy script from a checkout.

### The deploy script

Prerequisites: an Azure account with a subscription, and the
Azure CLI (`az`), signed in. The script runs from a checkout of
this repository - on your own machine with the Azure CLI
installed, or in Cloud Shell, which has it. Clone the repository
first:

```bash
git clone https://github.com/OriginDevIT/SignSeen.git
cd SignSeen
bash azure/deploy.sh <resource-group> [location]
```

The location defaults to `eastus`. The script prompts for the two
values it cannot generate for you - the database password
(letters and numbers only; it is embedded in `DATABASE_URL`) and
the Django secret key - or reads them from
`SIGNSEEN_DB_PASSWORD` and `SIGNSEEN_DJANGO_SECRET_KEY` when set.
Optional values (SMTP, Stripe, Google sign-in, Redis) are read
from the environment when set - see section 4 for the variable
names - or left blank to take the app defaults.

The script deploys the template twice, and that is unavoidable,
not an oversight: the web image cannot be built until the API app
has a URL (its `NEXT_PUBLIC_API_URL` is baked into the built
site), and the API app cannot know the web URL until the web app
exists. On the first deploy both apps run Microsoft's public
`containerapps-helloworld` image
(`mcr.microsoft.com/azuredocs/containerapps-helloworld:latest`)
as a stand-in, so the registry, the environment, the database,
and the apps exist and the deployment outputs carry the registry
name and both app URLs back. The script then builds the images
with `az acr build` - the build runs in the registry, so no local
Docker is needed - and deploys the template again with the real
images and the real web URL, so the API builds links and allows
CORS from the web origin. The script then runs migrations as the
`signseen-migrate` job, waits for it to succeed, and prints both
app URLs. The whole run takes about 15 minutes; the database is
the slow part.

If you deploy from a fork instead of this repository, the template
itself does not name the repository anywhere - the images are
built from your checkout by the script, so a fork needs no
template change. The button link still points at this
repository's `main` branch; a fork user deploys from a checkout
with the script, or edits the button link to their own raw file
URL.

## 2. Deploy by hand (Azure CLI)

Prerequisites: an Azure account with a subscription, the Azure
CLI, and a resource group. The hand path follows the same order
as the script (section 1).

```bash
git clone https://github.com/OriginDevIT/SignSeen.git
cd SignSeen
az login
az group create --name <resource-group> --location eastus
```

First deploy the template with the stand-in images, so the
registry and the apps exist and the deployment outputs carry the
registry name and both app URLs back:

```bash
az deployment group create \
  --resource-group <resource-group> --name signseen-azure-deploy \
  --template-file azure/azuredeploy.json \
  --parameters dbPassword=<letters-and-numbers-only> \
    djangoSecretKey=<generated-secret> \
  --query "properties.outputs.{acr:acrName.value, loginServer:acrLoginServer.value, api:apiUrl.value, web:webUrl.value}" \
  -o tsv
```

Then build and push the images (section 3), and deploy the
template again with the real images and the real web URL:

```bash
az deployment group create \
  --resource-group <resource-group> --name signseen-azure-deploy \
  --template-file azure/azuredeploy.json \
  --parameters dbPassword=<letters-and-numbers-only> \
    djangoSecretKey=<generated-secret> \
    apiImage=<login-server>/signseen/api:latest \
    webImage=<login-server>/signseen/web:latest \
    webUrl=<web-app-url-from-the-first-deploy>
```

To configure mail, Stripe, Google sign-in, or Redis at creation
time, pass the matching parameters (section 4) - or re-deploy
later with changed values. Validate the template locally before
deploying (no account or credentials needed):

```bash
python3 -m json.tool azure/azuredeploy.json > /dev/null
bash -n azure/deploy.sh
```

`python3 -m json.tool` checks the template parses; there is no
offline ARM validator on this machine, so the template is also
covered by `frontend/azure-deploy.test.ts`, which asserts every
resource, schedule, and environment variable against the app.
The database password and the Django secret key are `secureString`
parameters, so their values are not saved to the deployment
history and are not logged - the values live only in Key Vault.
The non-secret outputs (app URLs, registry name) are stored in
the deployment history in clear text.

## 3. Build and push the images, run migrations

The template creates the Container Registry but no images. Build
and push from the repository checkout with `az acr build` - the
build runs in the registry, so no local Docker is needed:

```bash
# API image: the backend Dockerfile builds it. No build arguments:
# the API takes all of its configuration as runtime environment.
# Run from the backend directory so the Dockerfile is found.
(cd backend && az acr build --registry <registry-name> --image signseen/api:latest .)

# Web image: build it AFTER the API app exists, because
# NEXT_PUBLIC_API_URL must name the real API origin - the apiUrl
# deployment output. NEXT_PUBLIC_* values are baked into the built
# site, so building before the API app exists bakes in the wrong
# origin and every API call fails. Add the two optional build
# arguments only if you provisioned those services, using the same
# Google OAuth client ID as googleOAuthClientId.
(cd frontend && az acr build --registry <registry-name> --image signseen/web:latest \
  --build-arg NEXT_PUBLIC_API_URL=<api-app-url> \
  --build-arg NEXT_PUBLIC_GOOGLE_CLIENT_ID=<optional> \
  --build-arg NEXT_PUBLIC_GHL_CHAT_WIDGET_ID=<optional> .)
```

Then run migrations as a one-off Container Apps Job execution:

```bash
az containerapp job start --name signseen-migrate --resource-group <resource-group>
```

Check the job execution's status - it must report Succeeded
before the app is usable:

```bash
az containerapp job execution list --name signseen-migrate --resource-group <resource-group> -o table
```

Migrations are not run by the apps: the API container starts
gunicorn directly, so a fresh database has no tables until this
job runs. The deploy script runs this step for you and waits for
it.

## 4. Environment variables

Variables listed with a blank default mean the app default
applies. Variables the template omits also mean the app default
applies - they are omitted on purpose, not forgotten:

- `DJANGO_ALLOWED_HOSTS` is set by the template:
  `.azurecontainerapps.io` on the API app, `localhost` on the
  jobs (which serve no HTTP). The app refuses to start with the
  wildcard host list when `DEBUG` is off; the startup probe needs
  no entry, because `/api/health/` answers without host
  validation. Add a custom domain to the API value when one is
  bound.
- `TWO_STEP_ENCRYPTION_KEY` and `WEBHOOK_ENCRYPTION_KEY` are
  omitted: when unset, both are derived from
  `DJANGO_SECRET_KEY`, so the API app and the jobs decrypt
  identically. If you set one on the API app, set the same
  value on every job that uses it.
- `DJANGO_SECURE_COOKIES` is omitted: Container Apps ingress
  always serves HTTPS with managed TLS, so the app's default
  (secure cookies on whenever DEBUG is off) is already right.
  There is no plain-HTTP stack to flip it for, unlike the AWS
  path.
- `DJANGO_HSTS_SECONDS` is set to `31536000` unconditionally,
  for the same reason.

API app (from the template parameters; the database URL and the
secret key reach the container as Key Vault references, not plain
values):

| Variable | Required | Value |
|---|---|---|
| `DATABASE_URL` | Yes, automatic | Built by the template from the Flexible Server hostname and `dbPassword`: `postgres://signseen:<db-password>@<server>.postgres.database.azure.com:5432/signseen`. Stored in Key Vault. The server enforces SSL, and the Postgres driver negotiates it - no extra setting is needed. |
| `DJANGO_SECRET_KEY` | Yes | Generated once per deployment. Set it as a parameter; the template cannot generate it, and the placeholder must be replaced before the first deploy. Stored in Key Vault. |
| `DJANGO_DEBUG` | Yes | `0`. Set by the template. |
| `DJANGO_BEHIND_TLS_PROXY` | Yes | `1`. Set by the template. TLS terminates at the Container Apps ingress. |
| `DJANGO_HSTS_SECONDS` | Yes | `31536000`. Set by the template. |
| `FRONTEND_URL` | Yes | The web app URL (or `http://localhost:3000` on the first deploy, before the web app exists). Set by the template from `webUrl`. The API builds signing, password-reset, and status links in emails from this value; left at its default, every emailed link points at localhost. |
| `CORS_ALLOWED_ORIGINS` | Yes | Same value as `FRONTEND_URL`. Set by the template. The API defaults to `http://localhost:3000,http://127.0.0.1:3000` only, so browsers block the frontend's calls until the web origin is listed. |
| `EMAIL_BACKEND` | No | `django.core.mail.backends.console.EmailBackend` by default (mail is only logged). Set to `django.core.mail.backends.smtp.EmailBackend` when you configure real mail. |
| `EMAIL_HOST` | No | SMTP host. Unset means no mail goes out. |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | No | SMTP credentials. |
| `EMAIL_PORT` / `EMAIL_USE_TLS` | No | `587` / `1` by default; the right values for most providers. |
| `DEFAULT_FROM_EMAIL` | No | Sending address, e.g. `SignSeen <hello@example.com>`. The app default names the hosted service; set your own. |
| `STRIPE_SECRET_KEY` / `STRIPE_PUBLISHABLE_KEY` / `STRIPE_PRICE_ID_MONTHLY` / `STRIPE_PRICE_ID_ANNUAL` / `STRIPE_WEBHOOK_SECRET` | No | Leave blank to run free-tier only. For premium: live keys and one Price ID per plan; register the webhook endpoint `https://<web-url>/api/billing/webhook/`. |
| `GOOGLE_OAUTH_CLIENT_ID` | No | Same Google OAuth client ID as `NEXT_PUBLIC_GOOGLE_CLIENT_ID` in the web image build. Leave unset for password-only sign-in. |
| `REDIS_URL` | No | Connection string of an Azure Cache for Redis instance or other Redis endpoint. Unset means the per-process cache fallback. |
| `PREMIUM_STORAGE_BYTES` | No | Premium storage cap in bytes. Empty means the app default (5 GB). |

Web app: the web app carries no runtime environment - the only
values the frontend needs are the `NEXT_PUBLIC_*` build
arguments from section 3, baked into the image at build time:

| Build argument | Required | Value |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | Yes | The API app URL, with no path after it: the frontend calls `${API_BASE}/api/...` against the API app directly. |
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
   (sections 2-3). It takes about 15 minutes; the database is
   the slow part.
2. The script runs the migrate job; on the hand path, run it
   yourself (`az containerapp job start --name signseen-migrate
   --resource-group <resource-group>`). The job execution must
   report Succeeded - check it with `az containerapp job
   execution list`.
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
   7. Check the scheduled jobs have run (the jobs' executions in
      the portal, or the Container Apps logs).
4. If you add a custom domain later, add it to the web app in the
   portal, re-deploy with `webUrl=https://<domain>`, and rebuild
   and push the web image with
   `NEXT_PUBLIC_API_URL=<api-app-url>` - the API URL does not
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

One Azure fact shapes these jobs differently from Railway's,
Fly.io's, and DigitalOcean's: a Container Apps Job is a separate
execution from the API app, but every job mounts the same Azure
Files share at `/app/media`. The two jobs that also delete files
- `cleanup-expired` (stale drafts) and
`enforce-billing-lifecycle` (purged accounts) - actually delete
the files here instead of silently no-opping from a separate
container.

Container Apps Jobs are billed only for the time they are running;
you are not billed while a job is idle between runs. The
every-minute webhook job starts a new execution each minute, so
its runs are short and frequent rather than one long run.

## Limits

- **Public-access database - the binding limit for real use.**
  The Flexible Server allows public network access, and its
  firewall rule authorizes `0.0.0.0` - the rule that allows
  connections from Azure services - so anyone with the database
  password can reach the database port. Use a generated password,
  rotate it if it leaks, and do not reuse it anywhere else. The
  hardening option is a private endpoint behind a virtual
  network, or the private-access (VNet-integrated) Flexible
  Server deployment - both are documented here, not built here,
  because the Container Apps environment would then need VNet
  integration too.
- **Two deploys on first deploy.** See section 1: the web image
  is built after the API app exists, and the API learns the web
  URL on the second deploy. Between the two deploys the apps run
  the stand-in image and report unhealthy, and the webhook job
  fails its runs - do not send real signing requests until the
  second deploy lands.
- **The button deploys the template only.** See section 1: the
  button provisions the infrastructure; the images are built
  afterwards with `az acr build` and swapped in with a second
  deploy. The button starts working once the template is on the
  `main` branch.
- **Images are built and pushed by hand.** Unlike DigitalOcean,
  Railway, and Fly.io, Azure has no build-from-repo step in the
  template: the template creates the registry, and the deployer
  (or the script) builds and pushes the two images with
  `az acr build`. The apps cannot serve the real site until the
  images are pushed - but unlike GCP, no local Docker is needed,
  because the build runs in the registry.
- **Build-time variables.** See section 5 step 4: changing a
  `NEXT_PUBLIC_*` value needs a web image rebuild and push, and a
  custom domain added later needs the same for the web origin.
- **Scale-to-zero cold starts.** Both apps run with a minimum of
  0 replicas, so the first request after idle waits for a
  container to start (a few seconds, longer for the API - the
  LibreOffice/WeasyPrint image is large). Set a minimum replica
  count in `azure/azuredeploy.json` if you would rather pay for
  a warm replica than wait.
- **One resource group per stack.** The app, job, database,
  bucket, and secret names are fixed (`signseen-api`,
  `signseen-web`, `signseen-db`); a second stack in the same
  resource group would collide on those names. Deploy to another
  resource group for a second stack. A second stack in another
  resource group is fine: the registry, storage account, Key
  Vault, and database server names carry a hash of the resource
  group, so they do not collide.
- **Single-zone database.** The `Standard_B1ms` server is
  single-zone with 7-day backups; it is not highly available, and
  the Burstable tier is a shared-CPU tier that throttles under
  sustained load. Deleting the resource group destroys the
  database - there is no snapshot kept. Back up first
  (section 7).
- **Secrets live only in Key Vault.** The database password and
  the Django secret key are `secureString` parameters, so their
  values are not saved to the deployment history and are not
  logged. The composed database URL is stored as a Key Vault
  secret, never as a plain environment value; the apps read both
  secrets by reference.
- **No bundled SMTP, no bundled cache.** See section 0: mail
  needs an external SMTP account (Azure Communication Services
  Email is a separate service, not provisioned here); the cache
  needs a Redis endpoint, or the app runs on the per-process
  cache fallback.
- **`DJANGO_ALLOWED_HOSTS` is the Container Apps suffix.** See
  section 4: add a custom domain to the API value when one is
  bound.
- **One region.** The template deploys in the resource group's
  region - but the app runs in that one region; change regions by
  deploying a second stack, not by editing this one.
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

Azure bills each resource separately. At the list prices below,
the always-on stack is about **$22 a month** in eastus:

| Item | Cost |
|---|---|
| API app, 1 vCPU / 2 GB, scale-to-zero | Within the free grant at low traffic (180,000 vCPU-seconds, 360,000 GiB-seconds, and 2 million requests free per month per subscription); above that, $0.000024 per vCPU-second, $0.000003 per GiB-second, $0.40 per million requests |
| Web app, 0.25 vCPU / 512 MB, scale-to-zero | Same free grant as the API (the grant is shared per subscription); above that, the same per-second rates |
| Postgres Flexible Server `Standard_B1ms`, single-zone | $12.41 / month |
| Postgres storage, 32 GB | $3.68 / month |
| Container Registry, Basic | About $5 / month (10 GB included) |
| Key Vault, 2 secrets | About $0.03 per 10,000 operations - pennies a month at this scale |
| Azure Files media share | Usage-based, by the GB stored; a few GB of documents cost under a dollar a month |
| Container Apps Jobs (migrate + 5 lifecycle jobs) | Billed per second while running only - minutes a day |
| Log Analytics workspace | Ingestion and retention by volume - small at this scale |
| **Total, always-on stack at low traffic** | **About $22 / month** |

Upgrades from there: a `Standard_D2ds_v5` database is about
$130 a month instead of $12.41, a warm minimum replica on either
app bills for every second it exists, and an Azure Cache for
Redis is priced separately (see
<https://azure.microsoft.com/pricing/details/cache/>). New Azure
accounts receive $200 in credit for the first 30 days - check the
current terms before budgeting.

Prices, allowances, and plan caps change; confirm the current
figures at <https://azure.microsoft.com/pricing/details/container-apps/>,
<https://azure.microsoft.com/pricing/details/postgresql/> and
<https://azure.microsoft.com/pricing/details/container-registry/>
before budgeting. (Checked December 2026.)

## 7. Backups, updating, deleting

Two things matter: the database and the media share (uploaded
documents, signed PDFs, witness photos). The server takes
automated backups with 7-day retention (enabled in the template);
take a manual copy before any risky change:

```bash
# Database (pg_dump over the public endpoint; the server name is
# in the deployment outputs).
PGPASSWORD=<db-password> pg_dump -h <server>.postgres.database.azure.com \
  -U signseen -d signseen > signseen-$(date +%F).sql

# Media share (copies the whole share to your machine; the storage
# account name is in the deployment outputs).
az storage file download-batch --source signseen-media \
  --destination ./signseen-media-$(date +%F) \
  --account-name <storage-account>
```

Keep backups off the subscription, and test a restore before you
need one: load the dump into a scratch Postgres and point a local
stack at it.

Updating: pull the repository, rebuild and push the images you
changed with `az acr build`, and re-deploy the template - or
re-run the deploy script, which does all three. Changing a
`NEXT_PUBLIC_*` value needs a web image rebuild (section 5 step
4). Changing a template parameter needs a re-deploy; changing the
template needs `az deployment group create` with the same
parameters.

Deleting: `az group delete --name <resource-group>` removes every
resource in the template - including the database and the media
share, with no snapshot kept. Back up first. The delete also
removes the two Key Vault secrets and the registry images.

## Troubleshooting

- **Pages load but sign-in / dashboard calls fail, or calls go
  to the wrong origin:** `NEXT_PUBLIC_API_URL` is still the
  placeholder from the first build, or was built with the wrong
  origin. Rebuild the web image with
  `--build-arg NEXT_PUBLIC_API_URL=<api-app-url>`, push it with
  `az acr build`, and re-deploy - editing a runtime variable
  alone does not rebuild the site, because the value is baked
  into the image.
- **Calls go to `localhost:8000`:** the web build ran with no
  `NEXT_PUBLIC_API_URL` at all. Same fix as above; also check
  `frontend/Dockerfile` declares the `ARG` lines (without them
  the build argument never reaches `npm run build`).
- **Sign-in succeeds, then immediately signs out, or the
  dashboard redirects to sign-in:** the API is not setting
  secure cookies, or the browser is reaching it over HTTP. Both
  apps serve HTTPS only; check you are opening the
  `*.azurecontainerapps.io` URL (or your mapped domain over
  HTTPS), not an `http://` address.
- **CORS errors in the browser console:** the web origin is not
  in the API's `CORS_ALLOWED_ORIGINS`. It is the web URL in the
  template; if you changed the app's domain, re-deploy with the
  new `webUrl`.
- **Emailed signing links point at localhost:** the second deploy
  has not landed yet, or `webUrl` was left empty. Re-deploy with
  the real web URL (section 2) - the first deploy deliberately
  leaves `FRONTEND_URL` at its default.
- **Signers get no email:** SMTP is not configured - mail is only
  logged to the API console. Set `emailBackend` to the SMTP
  backend and `emailHost` and friends as template parameters
  and re-deploy.
- **Migrate job fails:** the database is not up yet or
  `DATABASE_URL` is wrong. Check the job execution's logs in Log
  Analytics; the Flexible Server takes several minutes to become
  available after creation, so a migrate run started too early
  fails to connect. Wait for the server to report ready and run
  the job again.
- **Deploy fails with an image-pull error:** the images have not
  been pushed yet, or were pushed to the wrong registry. Push
  both images (section 3) and re-deploy - the apps cannot serve
  until the real images exist in the registry.
- **First deploy shows the apps as unhealthy:** expected. The
  stand-in image does not answer the health probes; the second
  deploy swaps in the real images and the apps become healthy.
- **App fails with a Key Vault access error on the first deploy:**
  the role assignment for the runtime identity can take a few
  minutes to propagate. Wait, then re-deploy - the second deploy
  creates a new revision, which resolves the secrets again.
- **Scheduled job never runs:** check its schedule in
  `azure/azuredeploy.json` and its executions in the portal. A
  run that exits non-zero is a failed run; check its logs in Log
  Analytics for the management command's error. A job that fails
  with a permissions error is usually the runtime identity: it
  needs AcrPull on the registry and Key Vault Secrets User on the
  vault (both set in the template).
- **Sealed PDF download fails:** the file was in the Azure Files
  share, so a redeploy does not wipe it - check the API logs
  instead. If the file is genuinely gone, the share may have been
  deleted by hand; restore from backup (section 7).
- **Deploy fails with a quota error:** a fresh subscription has
  low Container Apps and Flexible Server quotas in some regions.
  Request a quota increase in the portal, or deploy in `eastus`.
- **Deploy fails because a name is taken:** the registry,
  storage account, Key Vault, and database server names carry a
  hash of the resource group, so they are unique per resource
  group. If a deploy still reports a name conflict, it is a
  leftover from a deleted deployment - Key Vault and database
  server names stay reserved for a while after deletion. Deploy
  into a fresh resource group.

## Fresh-account end-to-end test

Fresh-account end-to-end test: not yet run. The template has been
validated locally only (the JSON parses, `bash -n` passes on the
deploy script, the resource types and property names match the
Microsoft Learn template reference, the CPU/memory pairs are valid
Consumption pairs, the cron expressions are five-field UTC, the
ports match the Dockerfiles, the healthcheck paths match the app,
the job commands and schedules match
[docs/self-hosting.md](self-hosting.md) section 4 exactly,
including the webhook job every minute, the Azure Files mount
point matches `MEDIA_ROOT`, the environment table matches the
settings defaults, and `frontend/azure-deploy.test.ts` asserts
all of it). A full schema validation of the template was attempted
with the published ARM deployment-template schema, but the
validator did not finish in 12 minutes on this machine - the
schema is large and deeply recursive - so that check is still
open for the owner run. A full click-through from a fresh Azure
account - subscription creation, the deploy script or the button,
the migrate job, plus the section 5 verification - is still an
owner step.
