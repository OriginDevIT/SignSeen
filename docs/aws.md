# Deploy the full stack to AWS

AWS hosts the whole stack as one CloudFormation stack: the Django
API and the Next.js web app as ECS Fargate services behind one
Application Load Balancer, a Postgres database on RDS, an EFS file
system for uploaded documents, and the five daily lifecycle jobs as
EventBridge Scheduler schedules. The configuration lives in
`aws/cloudformation.yaml`.

This is the full-stack counterpart to
[docs/vercel.md](vercel.md), which hosts the web app only and needs
an already-running API. On AWS there is no separate API host to
provision first: the stack creates the API, the web app, the
database, the storage, and the jobs together.

Read the Limits section before deploying: without a custom domain
and an ACM certificate the load balancer serves plain HTTP and
sign-in cookies are not Secure-flagged, so the default stack is for
trying the app out - add TLS (section 1) for anything real. Unlike
the DigitalOcean path, documents survive redeploys here: they live
on EFS, not on a container's disk.

## 0. What gets provisioned

| Resource | What it is | Where it lives |
|---|---|---|
| `ApiService` | Django API behind gunicorn (2 workers). Healthcheck: `/api/health/`. | ECS Fargate service, `backend/` image |
| `WebService` | Next.js web app, production build. Healthcheck: `/`. | ECS Fargate service, `frontend/` image |
| `LoadBalancer` | Application Load Balancer. Routes `/api/*` to the API service (with the `/api` prefix kept, so the API sees its own paths) and everything else to the web service. | Internet-facing, two public subnets |
| `Database` | Postgres 16 on RDS, `db.t4g.micro`, 20 GB gp3, encrypted, 7-day backups. The stack snapshots it instead of dropping it if the stack is deleted. | Private subnets, not publicly accessible |
| `MediaFileSystem` | EFS file system, encrypted, mounted at `/app/media` (`MEDIA_ROOT`) on the API tasks. Documents survive redeploys and restarts. | Mount targets in both public subnets |
| Scheduled jobs | `cleanup-expired`, `send-expiry-alerts`, `send-signing-reminders`, `enforce-billing-lifecycle`, `process-webhook-retries` - the same five jobs as [docs/self-hosting.md](self-hosting.md) section 4, on the same schedules. | EventBridge Scheduler schedules running the API task definition |
| `ApiRepository` / `WebRepository` | ECR repositories the two images are pushed to. | ECR |

The two services share one load balancer. The browser therefore
calls the API on the same origin, and the API builds links and
allows CORS from the load balancer's address (or the custom domain,
when one is configured).

External services AWS does NOT provide in this stack - provision
these first, or accept the stated fallback:

| Dependency | What to provision | If you skip it |
|---|---|---|
| Mail | An SMTP account, or Amazon SES (see below). Set `EmailBackend` to the SMTP backend and fill in `EmailHost` and friends. | Mail is only logged to the API console and **signers receive no copies** (signed-copy delivery and password resets do not go out). |
| Storage | Nothing to provision: the stack creates the EFS file system and mounts it on the API tasks. | Nothing - this path is the only one-click path where documents survive a redeploy. |
| Cache | Optional. An ElastiCache Valkey/Redis endpoint, set as `RedisUrl`. | Shared cache for the verify rate limiter and the login-failure counter; without it the API falls back to a per-process cache, so the two gunicorn workers count separately. |
| Stripe | Optional. A secret key, a publishable key, one Price ID per plan (monthly/annual), and a webhook signing secret. Register the webhook endpoint `https://<app-domain>/api/billing/webhook/` in the Stripe dashboard. | Billing endpoints answer 503 and the app runs free-tier only. |
| Google sign-in | Optional. One OAuth client ID, set as both `GOOGLE_OAUTH_CLIENT_ID` (stack parameter) and `NEXT_PUBLIC_GOOGLE_CLIENT_ID` (web image build argument). | Password-only sign-in; with no client ID the Google button is not offered. |
| TLS | Optional but recommended for anything real. A domain you control and an ACM certificate covering it in the same region, passed as `DomainName` and `CertificateArn`. | The load balancer serves plain HTTP and sign-in cookies are not Secure-flagged (see Limits). |

Amazon SES, the native mail option, is usage-based (Essentials
plan, $0.16 per 1,000 emails at low volume, as of December 2026 -
confirm at <https://aws.amazon.com/ses/pricing/>). Two SES facts
shape this deploy: new SES accounts start in the sandbox, so until
production access is granted SES only sends to verified addresses -
verify every sender and test recipient first, or use another SMTP
account. And SES SMTP credentials are created in the SES console;
they are not IAM access keys.

## 1. One-click deploy (CloudFormation console)

Prerequisites: an AWS account, and a card on file (every resource
in this stack is billed - see Costs; there is no free container
tier).

1. In the AWS console: **CloudFormation > Create stack > With new
   resources**, choose **Upload a template file**, and upload
   `aws/cloudformation.yaml` from a checkout of this repository.
2. Fill in the parameters. Only two are required:
   1. `DBPassword` - letters and numbers only (it is embedded in
      `DATABASE_URL`, so URL-reserved characters would break the
      connection string).
   2. `DjangoSecretKey` - generate one and paste it in. Never
      deploy with a placeholder:
      `python3 -c "import secrets; print(secrets.token_urlsafe(50))"`
   The rest can stay blank: blank means the app default applies
   (console mail, free-tier billing, password-only sign-in,
   per-process cache). To add TLS now, also set `DomainName` and
   `CertificateArn` - the certificate must already exist in the
   same region and cover the domain, and the domain must point at
   the load balancer DNS name (stack output) with a CNAME or Route
   53 alias record.
3. Acknowledge that the template creates IAM resources, and click
   **Create stack**. The stack takes about 15 minutes: RDS and EFS
   are the slow part. Nothing is running yet at the end of it - the
   services reference ECR image URIs that do not exist until you
   push the images (section 3).

The console flow is the one-click path: the template is the whole
deployment, and the console prompts for the parameters. There is no
Launch Stack button in this repository yet: a quick-create link
needs the template hosted at a public S3 URL, which only exists
once the owner publishes `aws/cloudformation.yaml` to one. When
that happens the button is a link of this shape, with the published
URL in place of the template address:

`https://console.aws.amazon.com/cloudformation/home?region=us-east-1#/stacks/create/review?templateURL=https://<bucket>.s3.<region>.amazonaws.com/cloudformation.yaml&stackName=signseen`

No button with a placeholder address is shipped here - a button
that points at a template that does not exist yet would fail on
click. Until the owner publishes the template, use the upload flow
above or the CLI flow in section 2.

If you deploy from a fork instead of this repository, the template
itself does not name the repository anywhere - the images are
built from your checkout in section 3, so a fork needs no template
change.

## 2. Deploy with the AWS CLI

Prerequisites: an AWS account, the AWS CLI (`aws`), Docker, and a
card on file.

```bash
git clone https://github.com/OriginDevIT/SignSeen.git
cd SignSeen
aws cloudformation deploy --template-file aws/cloudformation.yaml \
  --stack-name signseen --capabilities CAPABILITY_IAM \
  --parameter-overrides DBPassword=<letters-and-numbers-only> \
    DjangoSecretKey=<generated-secret>
```

`--capabilities CAPABILITY_IAM` is required because the template
creates the ECS execution role and the Scheduler role. To add TLS,
also pass `DomainName=<your-domain>` and
`CertificateArn=<acm-certificate-arn>`. To configure mail, Stripe,
Google sign-in, or Redis at creation time, pass the matching
parameters (section 4) - or update the stack later with the same
command and changed overrides.

Validate the template locally before creating or updating a stack
(no account needed):

```bash
cfn-lint aws/cloudformation.yaml
```

The template passes `cfn-lint` with one intentional warning
(W1011): the database password is embedded in `DATABASE_URL`
instead of a Secrets Manager dynamic reference, because the app
reads one `DATABASE_URL` string and ECS environment variables
cannot compose a secret value into a URL. The parameter is
`NoEcho`, so the value is visible only to console users who can
already read the stack.

## 3. Build and push the images, run migrations

The stack creates the ECR repositories but no images. Until the
images are pushed, both services show tasks failing to pull, and
the deployment circuit breaker may stop the first deployment -
that is expected. Build and push from the repository checkout:

```bash
# Read the stack outputs (repository URIs, app URL, cluster name).
aws cloudformation describe-stacks --stack-name signseen \
  --query "Stacks[0].Outputs" --output table

# Log Docker in to ECR (once per session).
aws ecr get-login-password --region <region> | docker login \
  --username AWS --password-stdin \
  <account-id>.dkr.ecr.<region>.amazonaws.com

# API image: the backend Dockerfile builds it.
docker build -t <api-repository-uri>:latest backend
docker push <api-repository-uri>:latest

# Web image: build it AFTER the stack exists, because
# NEXT_PUBLIC_API_URL must name the real app origin - the AppUrl
# stack output (the load balancer DNS name, or https://<domain>
# when a certificate is configured). NEXT_PUBLIC_* values are baked
# into the built site, so building before the stack exists bakes in
# the wrong origin and every API call fails. Add the two optional
# build arguments only if you provisioned those services, using the
# same Google OAuth client ID as GOOGLE_OAUTH_CLIENT_ID.
docker build \
  --build-arg NEXT_PUBLIC_API_URL=<app-url> \
  --build-arg NEXT_PUBLIC_GOOGLE_CLIENT_ID=<optional> \
  --build-arg NEXT_PUBLIC_GHL_CHAT_WIDGET_ID=<optional> \
  -t <web-repository-uri>:latest frontend
docker push <web-repository-uri>:latest
```

Then restart both services so they pick the images up (harmless
if a task already started), and run migrations as a one-off task:

```bash
aws ecs update-service --cluster signseen --service signseen-api \
  --force-new-deployment
aws ecs update-service --cluster signseen --service signseen-web \
  --force-new-deployment

# Migrations run as a one-off task on the API task definition, with
# the subnet and security group IDs from the stack outputs.
aws ecs run-task --cluster signseen \
  --task-definition signseen-api --launch-type FARGATE \
  --platform-version LATEST \
  --network-configuration "awsvpcConfiguration={subnets=[<subnet-a>,<subnet-b>],securityGroups=[<ecs-security-group>],assignPublicIp=ENABLED}" \
  --overrides '{"containerOverrides": [{"name": "api", "command": ["python", "manage.py", "migrate"]}]}'
```

Check the migrate task's logs in CloudWatch (`/signseen/api`) -
it must exit 0 before the app is usable. Migrations are not run by
the services: the API container starts gunicorn directly, so a
fresh database has no tables until this task runs.

## 4. Environment variables

Parameters listed with a blank default mean the app default
applies. Parameters the template omits also mean the app default
applies - they are omitted on purpose, not forgotten:

- `DJANGO_ALLOWED_HOSTS` is set by the template: the load balancer
  suffix (`.elb.amazonaws.com`), plus the custom domain on an
  HTTPS stack. The app refuses to start with the wildcard host
  list when `DEBUG` is off; health checks need no entry, because
  `/api/health/` answers without host validation even though the
  checks arrive at the container's private IP.
- `TWO_STEP_ENCRYPTION_KEY` and `WEBHOOK_ENCRYPTION_KEY` are
  omitted: when unset, both are derived from
  `DJANGO_SECRET_KEY`, so the API service and the scheduled tasks
  decrypt identically. If you set one on the API service, set the
  same value on every task that uses it.
- `EMAIL_BACKEND`, `EMAIL_PORT`, and `EMAIL_USE_TLS` are
  parameters here (unlike the other one-click paths, where they are
  dashboard fields): a CloudFormation stack is updated by changing
  parameters, not by editing a field, so mail has to be switchable
  from the template. The defaults are the app defaults (console
  backend, port 587, TLS on).

API service (from the stack parameters):

| Variable | Required | Value |
|---|---|---|
| `DATABASE_URL` | Yes, automatic | Built by the template from the RDS endpoint and `DBPassword`: `postgres://signseen:<password>@<rds-endpoint>:5432/signseen`. Do not hand-edit; the app's settings parse only the URL parts and drop the query string. |
| `REDIS_URL` | No | Connection string of an ElastiCache Valkey/Redis endpoint you provisioned. Unset means the per-process cache fallback. |
| `DJANGO_SECRET_KEY` | Yes | Generated once per stack (section 1). Set it as a parameter; the template cannot generate it, and the placeholder must be replaced before the first deploy. |
| `DJANGO_DEBUG` | Yes | `0`. Set by the template. |
| `DJANGO_BEHIND_TLS_PROXY` | Yes | `1`. Set by the template. TLS terminates at the load balancer when a certificate is configured; without one the header still reports the real scheme. |
| `DJANGO_SECURE_COOKIES` | Yes | `1` with a certificate, `0` without. Set by the template from `CertificateArn`. On a plain-HTTP stack the cookies must NOT be Secure-flagged, or browsers refuse to send them and nobody can sign in. |
| `DJANGO_HSTS_SECONDS` | Yes | `31536000` with a certificate, `0` without. Set by the template from `CertificateArn`. |
| `DJANGO_SECURE_SSL_REDIRECT` | Yes | `1` with a certificate, `0` without. Set by the template from `CertificateArn`; the app defaults it on when `DEBUG` is off, which would loop on a plain-HTTP stack. |
| `FRONTEND_URL` | Yes | The app URL: `https://<domain>` with a certificate, `http://<load-balancer-dns>` without. Set by the template. The API builds signing, password-reset, and status links in emails from this value; left at its `http://localhost:3000` default, every emailed link points at localhost. |
| `CORS_ALLOWED_ORIGINS` | Yes | Same value as `FRONTEND_URL`. Set by the template. The API defaults to `http://localhost:3000,http://127.0.0.1:3000` only, so browsers block the frontend's calls until the web origin is listed. |
| `EMAIL_BACKEND` | No | `django.core.mail.backends.console.EmailBackend` by default (mail is only logged). Set to `django.core.mail.backends.smtp.EmailBackend` when you configure real mail. |
| `EMAIL_HOST` | No | SMTP host, for example `email-smtp.us-east-1.amazonaws.com` for SES. Unset means no mail goes out. |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | No | SMTP credentials. For SES, create SMTP credentials in the SES console - they are not IAM access keys. |
| `EMAIL_PORT` / `EMAIL_USE_TLS` | No | `587` / `1` by default; the right values for SES and most providers. |
| `DEFAULT_FROM_EMAIL` | No | Sending address, e.g. `SignSeen <hello@example.com>`. The app default names the hosted service; set your own. |
| `STRIPE_SECRET_KEY` / `STRIPE_PUBLISHABLE_KEY` / `STRIPE_PRICE_ID_MONTHLY` / `STRIPE_PRICE_ID_ANNUAL` / `STRIPE_WEBHOOK_SECRET` | No | Leave blank to run free-tier only. For premium: live keys and one Price ID per plan; register the webhook endpoint `https://<app-domain>/api/billing/webhook/`. |
| `GOOGLE_OAUTH_CLIENT_ID` | No | Same Google OAuth client ID as `NEXT_PUBLIC_GOOGLE_CLIENT_ID` in the web image build. Leave unset for password-only sign-in. |

Web service: the web task definition carries no runtime
environment - the only values the frontend needs are the
`NEXT_PUBLIC_*` build arguments from section 3, baked into the
image at build time:

| Build argument | Required | Value |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | Yes | The app URL - this stack's own load balancer address (or `https://<domain>` with a certificate), with no path after it: the frontend calls `${API_BASE}/api/...` and the load balancer routes `/api/*` to the API service. |
| `NEXT_PUBLIC_GOOGLE_CLIENT_ID` | No | Same Google OAuth client ID as `GOOGLE_OAUTH_CLIENT_ID`. Also a build-time value. Leave unset for password-only sign-in; with no client ID the Google button is not offered. |
| `NEXT_PUBLIC_GHL_CHAT_WIDGET_ID` | No | GoHighLevel support-chat widget ID. Also a build-time value. Leave unset for no chat widget. |

The scheduled jobs in section 6 run the API task definition, so
they carry the API's environment - including
`DJANGO_SECRET_KEY`, so stored webhook and two-step secrets
decrypt identically. They do not serve HTTP, so they set no
allowed-hosts, CORS, or proxy variables. Migrations run as a
one-off task on the same definition (section 3).

## 5. First-deploy order and verification

1. Create the stack (console in section 1, or CLI in section 2).
   It takes about 15 minutes; RDS and EFS are the slow part.
2. Build and push both images (section 3), then force a new
   deployment on both services and run the migrate task. The
   migrate task must exit 0 - check its logs in CloudWatch
   (`/signseen/api`).
3. Verify it works:
   1. Open the app URL - the home page loads.
   2. Sign up for a free account, then sign in again.
   3. Upload a document and place a field - the draft saves.
   4. Send it to a second email you control and complete the
      signing ceremony, including the witness photo if required.
   5. Check the sealed PDF downloads and the public verify page
      accepts it.
   6. If you configured SMTP, confirm the signer received the
      signed copy by email.
   7. Check the scheduled jobs have run (EventBridge Scheduler in
      the console, or the tasks' CloudWatch logs).
4. If you add a custom domain later, update the stack with
   `DomainName` and `CertificateArn`, point the domain at the load
   balancer, and rebuild and push the web image with
   `NEXT_PUBLIC_API_URL=https://<domain>` - the old image still
   has the load balancer address baked in, and changing a
   `NEXT_PUBLIC_*` value needs a rebuild to take effect, same as
   on Vercel and DigitalOcean.

## 6. Daily jobs

| Job | Schedule (UTC) | Command |
|---|---|---|
| `cleanup-expired` | 03:15 daily | `python manage.py cleanup_expired` |
| `send-expiry-alerts` | 03:30 daily | `python manage.py send_expiry_alerts` |
| `send-signing-reminders` | Hourly | `python manage.py send_signing_reminders` |
| `enforce-billing-lifecycle` | 03:45 daily | `python manage.py enforce_billing_lifecycle` |
| `process-webhook-retries` | Every minute | `python manage.py process_webhook_retries` |

All five jobs keep their exact self-hosting schedules - including
the webhook job every minute, which DigitalOcean cannot do (its
shortest interval is 15 minutes). A failed delivery still retries
on the backoff (1m, 5m, 15m, 1h, 6h).

One AWS fact shapes these jobs differently from Railway's, Fly.io's,
and DigitalOcean's: a scheduled task runs the API task definition,
so it mounts the same EFS file system as the API service. The two
jobs that also delete files - `cleanup-expired` (stale drafts) and
`enforce-billing-lifecycle` (purged accounts) - actually delete the
files here instead of silently no-opping from a separate container.

Scheduled tasks are billed only for the time they are running;
you are not billed while a job is idle between runs.

## Limits

- **No TLS by default - the binding limit for real use.** Without
  `DomainName` and `CertificateArn` the load balancer serves plain
  HTTP, sign-in cookies are not Secure-flagged, and there is no
  HSTS header. That stack is for trying the app out, not for
  keeping signed documents or handling real signers - add a domain
  and an ACM certificate (section 1) before any real use. With a
  certificate, HTTP redirects to HTTPS and the cookies and HSTS
  flip on.
- **Images are built and pushed by hand.** Unlike DigitalOcean,
  Railway, and Fly.io, AWS has no build-from-repo step in the
  template: the stack creates the ECR repositories, and the
  deployer builds and pushes the two images (section 3). The
  services fail to pull until the push lands, and the deployment
  circuit breaker may stop the first deployment - run the
  `force-new-deployment` commands after pushing.
- **Build-time variables.** See section 5 step 4: changing a
  `NEXT_PUBLIC_*` value needs a web image rebuild and push, and a
  custom domain added later needs the same.
- **One stack per region.** The cluster, log groups, and ECR
  repositories carry fixed names (`signseen`, `signseen-api`,
  `signseen-web`); a second stack in the same region would collide
  on those names. Deploy to another region for a second stack.
- **Single-AZ database.** The `db.t4g.micro` instance is
  single-AZ with 7-day backups; it is not Multi-AZ. Deleting the
  stack snapshots the database instead of dropping it, and the EFS
  file system is retained on stack deletion - delete it by hand in
  the EFS console after backing up anything you need to keep, or
  it keeps billing for the storage it holds.
- **No bundled SMTP, no bundled cache.** See section 0: mail needs
  an external SMTP account or SES (and SES starts in the sandbox,
  so only verified addresses receive mail until production access
  is granted); the cache needs an ElastiCache endpoint, or the app
  runs on the per-process cache fallback.
- **`DJANGO_ALLOWED_HOSTS` is the load balancer suffix.** See
  section 4: add a custom domain to the task definition value if
  the stack serves one beyond the `DomainName` parameter.
- **One region.** The template is region-agnostic - deploy the
  stack in the region you want - but the app runs in that one
  region; change regions by creating a second stack, not by
  editing this one.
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
- **Tasks carry public IPs.** The Fargate tasks run in public
  subnets with public IPs so they can pull images without a NAT
  gateway. Their security group only accepts traffic from the load
  balancer, but the tasks are still directly addressable - keep
  untrusted workloads out of the VPC.

## Costs

AWS bills each resource separately, per second or per hour with a
monthly cap, plus data transfer. At the list prices below, the
always-on stack is about **$65 a month** in us-east-1:

| Item | Cost |
|---|---|
| API service, 0.5 vCPU / 1 GB, always on | $18 / month |
| Web service, 0.25 vCPU / 0.5 GB, always on | $9 / month |
| Application Load Balancer | $16 / month, plus $0.008 per LCU-hour of traffic |
| RDS Postgres `db.t4g.micro`, single-AZ | $12 / month |
| RDS storage, 20 GB gp3 | $2 / month |
| Public IPv4 addresses, 2 (one per task) | $7 / month |
| EFS media storage | Usage-based, by the GB stored; a few GB of documents costs a few dollars a month at most, and new accounts get 5 GB a month free for 12 months |
| Scheduled jobs (5) + migrate task | Billed per second while running only - minutes a day |
| CloudWatch Logs | Ingestion and storage by volume - small at this scale |
| **Total, always-on stack** | **About $65 / month** |

Upgrades from there: a Multi-AZ `db.t4g.small` database is about
$47 a month instead of $12, and an ElastiCache cache is priced
separately. The load balancer is the single biggest fixed cost and
there is no way around it in this template: it is what lets both
services share one address. New AWS accounts receive sign-up
credits (up to $200) that can offset the first bills - check the
current Free Tier terms before budgeting.

Prices, allowances, and plan caps change; confirm the current
figures at <https://aws.amazon.com/fargate/pricing/>,
<https://aws.amazon.com/elasticloadbalancing/pricing/>,
<https://aws.amazon.com/efs/pricing/>, and
<https://aws.amazon.com/ses/pricing/> before budgeting. (Checked
December 2026.)

## Troubleshooting

- **Pages load but sign-in / dashboard calls fail, or calls go
  to the load balancer DNS name:** `NEXT_PUBLIC_API_URL` is still
  the placeholder from the first build, or was built with the
  wrong origin. Rebuild the web image with
  `--build-arg NEXT_PUBLIC_API_URL=<app-url>`, push it, and run
  `force-new-deployment` on `signseen-web` - editing a runtime
  variable alone does not rebuild the site, because the value is
  baked into the image.
- **Calls go to `localhost:8000`:** the web build ran with no
  `NEXT_PUBLIC_API_URL` at all. Same fix as above; also check
  `frontend/Dockerfile` declares the `ARG` lines (without them
  the build argument never reaches `npm run build`).
- **Sign-in succeeds, then immediately signs out, or the
  dashboard redirects to sign-in:** the stack is plain HTTP but
  the cookies are Secure-flagged, or the reverse. Check the
  `DJANGO_SECURE_COOKIES` value on the API task definition: it
  must be `0` without a certificate and `1` with one. The template
  sets it from `CertificateArn`; if you changed the certificate
  after creation, update the stack so the value flips with it.
- **CORS errors in the browser console:** the web origin is not
  in the API's `CORS_ALLOWED_ORIGINS`. It is the app URL in the
  template; if you changed the app's domain, update the stack and
  redeploy the API service.
- **Emailed signing links point at localhost:** the API's
  `FRONTEND_URL` is still its default. It is the app URL in the
  template; if the app's domain changed, update the stack and
  redeploy the API service.
- **Signers get no email:** SMTP is not configured - mail is only
  logged to the API console. Set `EmailBackend` to the SMTP
  backend and `EmailHost` and friends as stack parameters and
  update the stack. If you use SES, check the account is out of
  the sandbox: in the sandbox SES only sends to verified
  addresses.
- **Tasks fail with CannotPullContainerImageError:** the images
  have not been pushed yet, or were pushed to the wrong
  repository. Push both images (section 3), then run
  `force-new-deployment` on both services - the deployment
  circuit breaker may have stopped the first deployment while the
  images were missing.
- **Migrate task fails:** the database is not up yet or
  `DATABASE_URL` is wrong. Check the task's logs in CloudWatch
  (`/signseen/api`); the RDS instance takes several minutes to
  become available after stack creation, so a migrate run started
  too early fails to connect.
- **Deploy is marked failed but the app answers:** check the
  healthcheck logs in CloudWatch. The API healthcheck is
  `/api/health/` on port 8000 and the web healthcheck is `/` on
  port 3000; a wrong target group port or a listener rule that
  sends `/api/*` to the web service makes the checks fail while
  the app runs fine.
- **Sealed PDF download fails:** the file was on EFS, so a
  redeploy does not wipe it - check the API logs instead. If the
  file is genuinely gone, the EFS file system may have been
  deleted by hand; restore from backup.
- **Stack delete leaves the database snapshot and the file
  system behind:** that is deliberate (see Limits). Delete the
  final snapshot in the RDS console and the file system in the EFS
  console once nothing on them is needed.
- **Scheduled job never runs:** check its schedule in
  `aws/cloudformation.yaml` and its last run in EventBridge
  Scheduler. A run that exits non-zero is a failed run; check its
  logs in CloudWatch (`/signseen/api`) for the management
  command's error.

## Fresh-account end-to-end test

Fresh-account end-to-end test: not yet run. The template has been
validated locally only (`cfn-lint` passes with one intentional
warning, documented in section 2; the ports match the Dockerfiles;
the healthcheck paths match the app; the job commands and schedules
match [docs/self-hosting.md](self-hosting.md) section 4 exactly,
including the webhook job every minute; the listener rules send
`/api/*` to the API service with its prefix kept; the EFS mount
point matches `MEDIA_ROOT`; the environment table matches the
settings defaults). A full click-through from a fresh AWS account -
console stack creation, image build and push, migrate task, plus
the section 5 verification - is still an owner step, as is
publishing the template to a public S3 URL so the Launch Stack
button in section 1 can be added.
