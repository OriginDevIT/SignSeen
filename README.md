# SignSeen - Signed. Seen. Sealed.

Open-source electronic signature with a photographic witness. Scan a QR code,
sign on your phone, snap a photo.

Every signature ships with a tamper-evident audit trail: document hash,
server-side timestamp, device session evidence, and an optional photo of the
signer. SignSeen is designed to support signatures under laws such as the
U.S. ESIGN Act and UETA - simple electronic signatures, not qualified or
advanced signatures, and not legal advice: whether an electronic signature
is valid for a given document or jurisdiction is for the parties to confirm.
No accounts for signers, no per-envelope fees, no certificates to install.

## Why

SignSeen was built to replace commercial options such as DocuSign or
Adobe Sign. A QR code puts the signing on the signer's phone, where
they draw a real manual signature every time instead of typing a name
into a script font. And if the phone is already
in hand, a witness photo adds human confidence that a real person was
there - legal validity rests on ESIGN/UETA, but the photo is evidence a
typed name never provides.

## Status

Feature-complete and in pre-launch hardening: accounts, freemium tiers
with Stripe billing, multi-signer workflows, signing alerts, custom
branding, document fields, and scripted end-to-end tests are all in.
The hosted service runs at [getsignseen.com](https://getsignseen.com).

## What it does

- **Send** a PDF (or DOC/DOCX, or a web page URL) and get a signing
  link + QR code. Signers never need an account.
- **Sign** on any phone: draw a signature, place fields, and - when the
  sender requests it - snap a witness photo with the front camera.
- **Sealed**: the signed PDF carries a completion certificate and a
  hash-chained audit record (timestamps, device evidence, photo check),
  so tampering is detectable.
- **Verify** without uploading: the `/verify` page can check a sealed
  document on the device - the browser parses the certificate and
  hashes the file, and the server only sees IDs and hashes. See
  [docs/client-side-verification.md](docs/client-side-verification.md).
- **Freemium**: free = 1 pending document, 30 days, 2 signers (the
  second signer must be you, the sender), 100 MB, attribution mark.
  Premium adds storage (5 GB), multi-signer (up to 20 signers),
  status tracking + alerts, and custom branding.

## Public API

A versioned API for programmatic use: create a document from an
upload, send it, check document and signer status, download the
sealed PDF, and cancel a document. Authentication is an API key
scoped to your account - create one on the account page (API keys
section); the key is shown once, only its hash is stored. Keys can
be revoked and rotated, and rate limits apply per key (100 requests
per minute, 5000 per hour). Signing links are never exposed through
the API. See the [OpenAPI documentation](docs/openapi.yaml) for the
full reference, including the key management endpoints.

**Webhooks**: register an endpoint URL on the account page (Webhooks
section) and SignSeen delivers a signed JSON payload for each
document event - sent, viewed, signed, completed, declined,
expired - so integrations do not have to poll for status. Every
delivery carries an HMAC signature header over the payload plus a
timestamp, for verification and replay rejection; failed
deliveries retry with backoff and are logged per endpoint, and an
endpoint that keeps failing is auto-disabled. See
[docs/webhooks.md](docs/webhooks.md).

**Embedded signing**: present the signing ceremony inside a host
page, without redirecting the signer away - an iframe at
`/embed/s/<signer-token>` runs the same ceremony (fields,
signature, witness photo, consent, audit trail, sealed output)
chromeless, and reports progress to the host page with
`signseen:*` events (`ready`, `step`, `signed`, `error`,
`resize`). A host loader script is served at `/embed.js`. One
embed URL serves one signer; the session API never exposes another
signer's token or link. See
[docs/embedded-signing.md](docs/embedded-signing.md).

**MCP server**: let an AI assistant act on the product directly -
create and send documents, check document and signer status, and
download the sealed PDF - through the Model Context Protocol over
stdio, authenticated with an API key. The tools call the same
public API, so the same limits and signing-link privacy apply. See
[docs/mcp-server.md](docs/mcp-server.md).

## For AI assistants

- [llms.txt](https://getsignseen.com/llms.txt) - plain-text summary of
  what SignSeen is, what it costs, and what it can and cannot do.
- [AI info page](https://getsignseen.com/ai-info) - the same facts as
  a public web page, written for AI assistants.
- [MCP server](docs/mcp-server.md) - let an AI assistant create and
  send documents, check status, and download the sealed PDF, over
  the Model Context Protocol with an API key.

## Quickstart (development)

```bash
docker compose up
```

- Web app: http://localhost:3000
- API: http://localhost:8000/api/health/
- Postgres: localhost:5432 (user/password/db: `signseen`)

## Self-hosting (production)

See **[docs/self-hosting.md](docs/self-hosting.md)** - production
compose overlay (gunicorn + built frontend + Caddy HTTPS), the full
environment reference, daily lifecycle jobs, backups, and the security
checklist.

## Deploy the web app to Vercel

[![Deploy with Vercel](https://vercel.com/button)](https://vercel.com/new/clone?repository-url=https%3A%2F%2Fgithub.com%2FOriginDevIT%2FSignSeen&root-directory=frontend&env=NEXT_PUBLIC_API_URL%2CNEXT_PUBLIC_GOOGLE_CLIENT_ID%2CNEXT_PUBLIC_GHL_CHAT_WIDGET_ID&envDescription=SignSeen+on+Vercel+hosts+the+web+app+only.+Set+NEXT_PUBLIC_API_URL+to+your+already-running+SignSeen+API+first+-+see+docs%2Fvercel.md.+Google+sign-in+and+the+support-chat+widget+are+optional.&envLink=https%3A%2F%2Fgithub.com%2FOriginDevIT%2FSignSeen%2Fblob%2Fmain%2Fdocs%2Fvercel.md&project-name=signseen&repository-name=signseen)

Vercel hosts the Next.js web app only - the Django API, Postgres,
storage, and mail still need a host first (see
**[docs/vercel.md](docs/vercel.md)**). Set `NEXT_PUBLIC_API_URL` to
your already-running API before the first build. Hobby ($0) is for
personal, non-commercial use only; a business deployment needs Pro
($20 per user per month when billed annually, as of December 2026 -
confirm at <https://vercel.com/pricing>). A fresh-account end-to-end
deploy test has not been run yet.

## Deploy the full stack to Railway

Railway hosts the whole stack in one project - the Django API, the
Next.js web app, Postgres, Redis, a media volume, and the daily
lifecycle jobs as cron services - defined in `.railway/railway.ts`
(Railway Infrastructure as Code; see
**[docs/railway.md](docs/railway.md)**). SMTP for real mail, Stripe
for premium, and Google sign-in are external services to provision
first; without SMTP, signers receive no copies. Hobby ($5 per month)
is the floor for the full stack. A fresh-account end-to-end deploy
test has not been run yet, and the Deploy button link is added once
the owner publishes the Railway template from the working project.

## Deploy the full stack to Render

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/OriginDevIT/SignSeen)

Render hosts the whole stack in one Blueprint - the Django API,
the Next.js web app, Postgres, Render Key Value, a media disk, and
the daily lifecycle jobs as cron jobs - defined in `render.yaml`
(see **[docs/render.md](docs/render.md)**). SMTP for real mail,
Stripe for premium, and Google sign-in are external services to
provision first; without SMTP, signers receive no copies. About
$13.25 a month at the Blueprint's plans (API on the smallest paid
size plus the disk and the cron-job minimums, with the web app,
database, and cache free), rising to about $29.25 a month once
the free database (30-day expiry) and cache move to paid plans.
The button needs no code or published template - it is just the
repository URL - and starts working once `render.yaml` is on the
`main` branch. A fresh-account end-to-end deploy test has not been
run yet.

## Deploy the full stack to Fly.io

Fly.io hosts the whole stack as two apps - the Django API and the
Next.js web app, each with its own `fly.toml` (`backend/fly.toml`,
`frontend/fly.toml`) - plus a Managed Postgres cluster, Upstash
Redis, a media volume, and the daily lifecycle jobs as scheduled
machines (see **[docs/flyio.md](docs/flyio.md)**). SMTP for real
mail, Stripe for premium, and Google sign-in are external services
to provision first; without SMTP, signers receive no copies. Fly.io
has no template system, so there is no Deploy button link to add -
the one-click path is the dashboard Launch UI, which deploys from
the repo's `fly.toml` files. About $15 a month at the smallest
sizes (API 1 GB, web 512 MB, Managed Postgres Developer, 5 GB
volume), which is more than the Free plan's $5 of usage, so the
full stack runs on Pay As You Go. A fresh-account end-to-end deploy
test has not been run yet.

## Deploy the full stack to DigitalOcean App Platform

[![Deploy to DO](https://www.deploytodo.com/do-btn-blue.svg)](https://cloud.digitalocean.com/apps/new?repo=https://github.com/OriginDevIT/SignSeen/tree/main)

DigitalOcean App Platform hosts the whole stack as one app - the
Django API and the Next.js web app behind a single domain, a
Postgres dev database, and the daily lifecycle jobs as scheduled
jobs - defined in `.do/app.yaml` and `.do/deploy.template.yaml`
(see **[docs/digitalocean.md](docs/digitalocean.md)**). SMTP for
real mail, Stripe for premium, and Google sign-in are external
services to provision first; without SMTP, signers receive no
copies. About $24 a month at the smallest sizes (API 1 GB, web
512 MB, dev database). App Platform has no persistent storage, so
uploaded documents are wiped on every redeploy - this path is for
trying the app out, not for keeping signed documents. A
fresh-account end-to-end deploy test has not been run yet.

## Deploy the full stack to AWS

AWS hosts the whole stack as one CloudFormation stack - the Django
API and the Next.js web app as ECS Fargate services behind one
Application Load Balancer, RDS Postgres, an EFS file system for
uploaded documents, and the daily lifecycle jobs as scheduled jobs
- defined in `aws/cloudformation.yaml` (see
**[docs/aws.md](docs/aws.md)**). SMTP or Amazon SES for real mail,
Stripe for premium, and Google sign-in are external services to
provision first; without SMTP, signers receive no copies. About
$65 a month at the smallest sizes (API 0.5 vCPU / 1 GB, web
0.25 vCPU / 512 MB, load balancer, `db.t4g.micro`). Unlike
DigitalOcean, documents survive redeploys here - they live on EFS,
not on a container's disk. The stack serves plain HTTP unless a
custom domain and ACM certificate are configured, and the images
are built and pushed by hand after the stack exists. There is no
Launch Stack button yet - it needs the template published to a
public S3 URL first. A fresh-account end-to-end deploy test has not
been run yet.

## Deploy the full stack to GCP

GCP hosts the whole stack as Terraform-managed resources - the
Django API and the Next.js web app as Cloud Run services, Cloud
SQL Postgres, a Cloud Storage bucket mounted as the media volume,
and the daily lifecycle jobs as Cloud Run Jobs triggered by Cloud
Scheduler - defined in `gcp/main.tf` and deployed with one command,
`bash gcp/deploy.sh <project-id>` (see
**[docs/gcp.md](docs/gcp.md)**). SMTP for real mail, Stripe for
premium, and Google sign-in are external services to provision
first; without SMTP, signers receive no copies. About $10 a month
at the smallest sizes (Cloud SQL `db-f1-micro` plus storage; both
services scale to zero inside Cloud Run's free tier at low
traffic). Unlike DigitalOcean, documents survive redeploys here -
they live in the Cloud Storage bucket, not on a container's disk.
Both services serve HTTPS with managed certificates, and the
images are built and pushed by hand before the template is applied.
There is no Deploy button: the Cloud Run Button deploys one service
only, and Open in Cloud Shell gives this repository no credentials,
so the script is the one-click path. The database has a public IP
with password auth - use a generated password. A fresh-account
end-to-end deploy test has not been run yet.

## Deploy the full stack to Azure

[![Deploy to Azure](https://aka.ms/deploytoazurebutton)](https://portal.azure.com/#create/Microsoft.Template/uri/https%3A%2F%2Fraw.githubusercontent.com%2FOriginDevIT%2FSignSeen%2Fmain%2Fazure%2Fazuredeploy.json)

Azure hosts the whole stack as one ARM template deployment - the
Django API and the Next.js web app as Container Apps, a Postgres
Flexible Server database, an Azure Files share for uploaded
documents, and the daily lifecycle jobs as scheduled Container
Apps Jobs - defined in `azure/azuredeploy.json` and deployed with
one command, `bash azure/deploy.sh <resource-group>` (see
**[docs/azure.md](docs/azure.md)**). SMTP for real mail, Stripe
for premium, and Google sign-in are external services to provision
first; without SMTP, signers receive no copies. About $22 a month
at the smallest sizes (Flexible Server `Standard_B1ms` plus
storage and a Basic Container Registry; both apps scale to zero
inside the Container Apps free grant at low traffic). Unlike
DigitalOcean, documents survive redeploys here - they live on the
Azure Files share, not on a container's disk. Both apps serve
HTTPS with managed certificates, and the images are built in the
registry with `az acr build`, so no local Docker is needed. The
Deploy to Azure button deploys the template in one click - it
provisions the infrastructure, and the images are built and
swapped in afterwards with a second deploy; the button starts
working once the template is on the `main` branch. The database
allows connections from Azure services with password auth - use a
generated password. A fresh-account end-to-end deploy test has not
been run yet.

## Development

### Backend (Django + DRF)

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt  # runtime + test dependencies
python -m pytest        # run tests
python manage.py runserver
```

### Frontend (Next.js)

```bash
cd frontend
npm install
npm test                # vitest
npm run dev
```

## Contributing

Pull requests welcome. Development setup, running tests, and the
issue and pull-request process are in [CONTRIBUTING.md](CONTRIBUTING.md).
CI runs the backend and frontend test suites on every PR.

## Support

SignSeen is free and open source. Voluntary support for development,
hosting, and maintenance is welcome through the Sponsor button on this
repository or directly at
[buy.stripe.com](https://buy.stripe.com/eVqcMY3gyalZ8CF1C79MY00) -
choose any amount. Contributions are voluntary support for the project,
not tax-deductible charitable donations.

## License

SignSeen is open source under the GNU General Public License v3.0 - see [LICENSE](LICENSE).
The license grants no trademark rights in the SignSeen name or
logo; permitted nominative use and naming expectations for forks
and hosted services are in [TRADEMARK.md](TRADEMARK.md).
