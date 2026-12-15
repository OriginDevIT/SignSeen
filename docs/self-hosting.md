# Self-hosting SignSeen

SignSeen is GPL-3.0 open source. This guide runs the production stack -
Django API behind **gunicorn**, the Next.js app as a **production build**,
Postgres, Redis (shared cache for the verify rate limiter and the
login-failure counter), and Caddy for automatic HTTPS - on one Linux host
with Docker. It is the same shape as the hosted deployment at
getsignseen.com.

> The base `docker-compose.yml` is a **development** stack (Django's dev
> server, Next dev mode, a throwaway secret). Never expose it to the
> internet as-is; always layer `docker-compose.prod.yml` on top.

## License: GPL-3.0 and hosting

SignSeen is licensed under the GNU General Public License v3.0
(GPL-3.0); the full text is in `LICENSE` at the repository root.
What that means for a self-hosted install, in plain terms:

- **Running it is unrestricted.** Hosting SignSeen for an
  organization, for clients, or as a paid service is allowed.
  Letting people use the software over a network does not by
  itself trigger copyleft obligations: GPL-3.0 has no
  network-use clause, so network users of a hosted install are
  not owed the source code merely for using it.
- **Modifying it privately is unrestricted.** Changes made for a
  deployment and kept within the organization carry no
  publication obligation.
- **Distributing modified versions triggers copyleft.** Giving
  someone a copy of SignSeen, modified or not - an installable
  package, a container image, a fork handed to a client - is
  distribution. Distributed copies stay under GPL-3.0, and the
  corresponding source code, including modifications, must be
  made available to the recipients under GPL-3.0 terms, with
  license notices kept intact.
- **No warranty.** The software is provided as-is, without
  warranty of any kind, and the license limits liability as
  stated in `LICENSE`. Operating a deployment - backups,
  updates, data protection duties toward its users - is the
  operator's responsibility.

This section is a plain-language summary, not legal advice, and
it does not replace the license text. Questions about a specific
distribution model belong with a lawyer who knows the facts.

## 1. Prerequisites

- A Linux host (2 GB RAM minimum; the LibreOffice/WeasyPrint intake
  converters are the hungry part) with Docker + Docker Compose
  v2.24 or newer (the production and staging overlays use the
  `!reset` merge tag, added in Compose v2.24; check with
  `docker compose version`).
- A DNS name pointing at the host (Caddy gets a Let's Encrypt
  certificate for it automatically; ports 80 and 443 must be
  reachable - they are the only ports the production stack
  publishes).

## 2. Configure

```bash
git clone https://github.com/OriginDevIT/SignSeen.git
cd SignSeen
cp .env.prod.example .env.prod
```

Edit `.env.prod`:

| Value | Notes |
|---|---|
| `DOMAIN` | Your public hostname. |
| `POSTGRES_PASSWORD` | Long random password for the bundled Postgres. |
| `DJANGO_SECRET_KEY` | Generate: `python3 -c "import secrets; print(secrets.token_urlsafe(50))"` |
| `FRONTEND_URL` | `https://<DOMAIN>` - used in signing/reset/status links in emails. |
| `EMAIL_*` | An SMTP account for email verification, sender confirmation codes, signed-copy delivery, and password resets. Without it, mail is logged to the API console, **signers will not receive copies**, and anonymous senders cannot confirm their address to send at all. See the email verification note below. |
| `STRIPE_*` | Optional. Leave blank to run free-tier only. For premium: a secret key, a publishable key, one Price ID per plan (monthly/annual), and a webhook signing secret - register the webhook endpoint `https://<DOMAIN>/api/billing/webhook/` in the Stripe dashboard. |
| `GOOGLE_OAUTH_CLIENT_ID` / `NEXT_PUBLIC_GOOGLE_CLIENT_ID` | Optional Google sign-in (same client ID in both). |
| `NEXT_PUBLIC_GHL_CHAT_WIDGET_ID` | Optional GoHighLevel support-chat widget. |
| `PREMIUM_STORAGE_BYTES` | Premium storage cap (default 5 GB). |

**Email verification requires working SMTP.** New password accounts
start unverified and verify through a link sent by email. With the
default console email backend (no `EMAIL_HOST` configured) that link
only reaches the API server log, so nobody can verify. Until an
account's email is verified, document claiming does not run - owner-less
documents sent from that address stay unclaimed - and the
signed-documents archive does not unlock: documents signed with that
address are not listed for the account, and signer archive access
requires a verified email. Configure real SMTP (`EMAIL_BACKEND` set to
the SMTP backend, plus `EMAIL_HOST` and credentials) before opening
signups, and confirm a verification email arrives end to end. Accounts
created through Google sign-in or SSO start verified, because the
provider asserts the address. Anonymous sending needs SMTP too: a
sender without a verified account matching the sender address
confirms control of that address with a code emailed to it before
signing links go out, so with the console backend no anonymous
document can be sent.

## 3. Launch

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml \
  --env-file .env.prod up --build -d
docker compose -f docker-compose.yml -f docker-compose.prod.yml \
  --env-file .env.prod logs -f api web caddy
```

Migrations run on API startup. Open `https://<DOMAIN>` - you should see
the app, with a valid certificate once Caddy finishes provisioning
(under a minute on first boot).

## 4. Schedule the daily jobs

Four management commands keep the data lifecycle honest. Run them from
cron on the host (times are examples):

```cron
# Expired pending documents (free tier: 30-day window) + orphan cleanup
15 3 * * * cd /path/to/SignSeen && docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod exec -T api python manage.py cleanup_expired
# Expiring-soon alerts for premium senders
30 3 * * * cd /path/to/SignSeen && docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod exec -T api python manage.py send_expiry_alerts
# Signing-deadline reminders (7d, 3d, 1d before the deadline; docs/deadlines-and-reminders.md)
0 * * * * cd /path/to/SignSeen && docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod exec -T api python manage.py send_signing_reminders
# Billing lifecycle: suspended 180d -> expired; expired 180d -> documents purged
45 3 * * * cd /path/to/SignSeen && docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod exec -T api python manage.py enforce_billing_lifecycle
# Annual Premium renewal reminders: one email 30 to 60 days before renewal
0 4 * * * cd /path/to/SignSeen && docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod exec -T api python manage.py send_annual_renewal_reminders
# Webhook retries: failed deliveries retry with backoff (docs/webhooks.md)
* * * * * cd /path/to/SignSeen && docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod exec -T api python manage.py process_webhook_retries
```

### Announcing a terms change

The Terms promise account holders are emailed at least 14 days before
material changes take effect. When new terms are posted, run this once
from the host (not on a schedule) with the new version - the "last
updated" date - and the date the new terms take effect, at least 14
days out. The notice is recorded, so re-running it for the same version
never re-sends:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod exec -T api python manage.py send_terms_notice --terms-version 2026-11-25 --effective-date 2026-12-09
```

## 5. Backups

Two things matter: the database and the media volume (uploaded
documents, signed PDFs, witness photos).

```bash
# Database
docker compose -f docker-compose.yml -f docker-compose.prod.yml \
  --env-file .env.prod exec -T db pg_dump -U signseen signseen > signseen-$(date +%F).sql
# Media volume
docker run --rm -v signseen_media:/data -v "$PWD":/backup alpine \
  tar czf /backup/signseen-media-$(date +%F).tar.gz -C /data .
```

(The media volume name is `<project>_media`; check `docker volume ls`.)
Keep backups off the host, and test a restore before you need one:
load the dump into a scratch Postgres and point a local stack at it.

## 6. Updating

```bash
git pull
docker compose -f docker-compose.yml -f docker-compose.prod.yml \
  --env-file .env.prod up --build -d
```

## 7. Security checklist

The production overlay already sets: `DJANGO_DEBUG=0`, a required
secret key, host allow-listing to your domain, HSTS (1 year), secure
session/CSRF cookies, `X-Frame-Options: DENY`, and TLS via Caddy with
the API trusting its `X-Forwarded-Proto`. It also publishes no host
ports for the API, web app, or Postgres - the development stack's
8000/3000/5432 mappings are dropped in the merged configuration, so
Caddy on 80/443 is the only way in from outside the host and the
database is reachable only over the compose network (section 8
shows how to verify this). With `DJANGO_DEBUG=0` the
app also refuses to start on a missing, placeholder, or short
secret key, or on a wildcard host list - a deployment that forgets
either fails loudly instead of serving with development defaults.
With `DEBUG` off the app also defaults to redirecting HTTP to
HTTPS and sending HSTS for a year (subdomains included, preload
off - preload is hard to undo and needs a separate submission).
The production overlay sits behind Caddy and trusts its
`X-Forwarded-Proto`, so the redirect does not loop. An http-only
self-host (no TLS anywhere) opts out deliberately:
`DJANGO_SECURE_SSL_REDIRECT=0`, `DJANGO_HSTS_SECONDS=0`, and
`DJANGO_SECURE_COOKIES=0` in the API environment. Behind any other
TLS-terminating proxy, set `DJANGO_BEHIND_TLS_PROXY=1` - without
it every request looks like plain HTTP and the redirect loops.

Built into the app:

- **Stored files require authorization.** Original and sealed PDFs,
  witness photos, and signature images are served by the API only to
  the document owner, the draft-token holder, a signer session for
  the document, or through a short-lived signed download link issued
  in payloads to those callers. There is no public media route; the
  only public stored file is a brand logo, which signers see in the
  ceremony. Direct `/media/...` links from older versions stop
  working.
- **URL→PDF intake and webhook delivery are SSRF-guarded.** Any URL
  the server is asked to render, and any webhook receiver it is
  asked to POST to, must resolve only to public addresses
  (loopback, private, link-local/metadata, and reserved ranges are
  refused), subresource fetches are validated the same way, and
  redirects are refused - the URL you give must be the final one.
  Residual risk: DNS can change between the check and the fetch
  (rebinding). For a deployment that allows untrusted senders, add
  egress firewall rules denying the container network access to
  private ranges and the cloud metadata address as the outer
  layer.
- **Login is brute-force throttled** per email+IP (default: 10 failures
  per 15 minutes, then HTTP 429 until the window lapses;
  `LOGIN_MAX_FAILED_ATTEMPTS` / `LOGIN_FAILURE_WINDOW_SECONDS`).
- Uploads are size-capped (25 MB documents, 5 MB images) and documents
  are type-checked at intake (PDF/DOC/DOCX/URL only) by magic bytes,
  not just extension: PDF header, DOC OLE2 signature, and a DOCX zip
  container carrying `word/document.xml`. DOC/DOCX conversion runs
  headless LibreOffice with a per-conversion profile whose macro
  security level refuses document macros. Residual risk: conversion
  still parses untrusted documents in a large native binary, so keep
  the API container isolated (no cloud credentials, egress rules) as
  the outer layer.
- Passwords are stored as salted hashes; signing links use unguessable
  tokens; the Stripe webhook verifies signatures.

Your part:

- Never set `URL_FETCH_ALLOW_PRIVATE=1` in production (it disables the
  SSRF guard for local development).
- Keep the host, Docker, and the repo checkout updated.
- Restrict who can read `.env.prod` - it holds every secret.
- If you enable billing, use **live** Stripe keys only in production,
  and confirm the webhook endpoint shows successful deliveries in the
  Stripe dashboard after your first test purchase.

## 8. Cloudflare and client IP addresses

Cloudflare in front of the host is optional. The Caddyfile works
both ways, and the difference is which client address the API sees:

- **Without Cloudflare** (DNS points straight at the host): Caddy
  terminates TLS itself, as in section 3. For `/api/*` requests
  Caddy overwrites `X-Forwarded-For` with the direct peer address,
  which is the client address. The bundled compose overlays set
  `TRUST_PROXY_FORWARDED_FOR=1` by default, so the API honours that
  single overwritten value and each client gets its own rate-limit
  bucket. Leave `TRUST_CF_CONNECTING_IP` unset (the default is
  off): the API ignores any `CF-Connecting-IP` header a client
  sends, including the copy Caddy places in `X-Forwarded-For` when
  the header is present, so a forged header cannot choose a
  rate-limit bucket.
- **With Cloudflare** (DNS proxied through Cloudflare): Cloudflare
  overwrites `CF-Connecting-IP` with the real client address, and
  Caddy copies that value into `X-Forwarded-For` for `/api/*`
  requests. Set `TRUST_CF_CONNECTING_IP=1` in `.env.prod` (or
  `.env.staging`) so the API honours the header, and set the
  Cloudflare SSL/TLS mode to Full (Strict) so the
  Cloudflare-to-origin leg stays encrypted and certificate-checked.
  Without the flag, a Cloudflare deployment's rate limits key on
  the proxy peer address and all clients share one bucket per
  limiter: the forwarded-for value Caddy copied from
  `CF-Connecting-IP` is not trusted while the Cloudflare flag is
  off, because the API cannot tell a Cloudflare-set header from a
  forged one. When both flags are on, `CF-Connecting-IP` takes
  precedence over `X-Forwarded-For`: it is written directly by the
  Cloudflare edge, while an intermediate proxy may have rewritten
  `X-Forwarded-For` to its own peer address.

How the API uses client addresses: every rate limiter - login
failures, signup, password reset, email verification resend, and
the public verification limiter - resolves the client address
through one helper (`backend/apps/core/client_ip.py`), in this
order: `CF-Connecting-IP` when `TRUST_CF_CONNECTING_IP=1`, then
`X-Forwarded-For` when `TRUST_PROXY_FORWARDED_FOR=1` and the value
parses as exactly one IP address, then the peer address of the
connection the API receives. A multi-value `X-Forwarded-For` chain
or an unparsable value falls back to the peer address, because a
chain means an appending proxy rather than the single overwritten
value the flag attests to. Behind Caddy the peer address is the
Caddy container, so a deployment with both flags off shares one
bucket across clients for the address-keyed part of each limit;
the per-email caps still apply per account. The code default for
both flags is off. The bundled compose overlays turn
`TRUST_PROXY_FORWARDED_FOR` on because the bundled Caddy proxy
always overwrites the header; set `TRUST_PROXY_FORWARDED_FOR=0`
in `.env.prod` (or `.env.staging`) to turn it back off. The base
compose file has no proxy in front of the API and does not set
the flag.

Trust boundary: `TRUST_PROXY_FORWARDED_FOR=1` is only safe when
every request reaches the API through a proxy that overwrites
`X-Forwarded-For`. Never enable it when clients can reach the API
directly (for example a published API port with no proxy in front,
or a proxy that appends to the header instead of replacing it):
a client-supplied value would then choose its own rate-limit
bucket. In the bundled stack the compose files enforce this: the
production and staging overlays drop the development stack's
published ports for the API (8000), web app (3000), and Postgres
(5432) with the `!reset` merge tag (Compose v2.24 or newer), so in
the merged configuration none of the three publishes a host port
and Caddy on 80/443 is the only way in. (A plain `ports` list in
an overlay would not do this: Compose appends port mappings when
merging files, so a loopback mapping would leave the base file's
all-interfaces mapping in place.) Staging Mailpit binds
`127.0.0.1` only for the same reason. Verify the merged result
before or after launch:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml \
  --env-file .env.prod config | grep -A 4 ports
# Only caddy lists published ports (80 and 443); api, web, and db
# have no ports entry at all.
ss -tlnp | grep -E ':(8000|3000|5432)\b'
# No output: nothing listens on those ports on the host.
```

A host firewall that allows only 80/443 (plus SSH) inbound is
still worth having as defense in depth - it covers a future
overlay edit or an extra compose file re-publishing a port - but
it is no longer the only thing keeping the API and database off
the network. Note that Docker's published ports bypass some
host firewall setups (ufw rules in particular), which is why the
compose files not publishing the ports is the primary control.

`CF-Connecting-IP` is only meaningful when the
origin accepts traffic solely through Cloudflare. If the host is
also reachable directly, any client can bypass Cloudflare, send a
forged `CF-Connecting-IP` header, and choose its own rate-limit
bucket even with the flag on. In a Cloudflare deployment, restrict
inbound 80/443 at the host firewall to Cloudflare address ranges
(or use an authenticated origin pull) so the header cannot be
forged by bypassing Cloudflare. The Caddyfile does not strip the
header: Caddy cannot distinguish a forged header from a
Cloudflare-set one, and its matcher keys on the header's presence
to rebuild `X-Forwarded-For`, so the app-level flag is the
enforcement point.

## 9. Settings reference

Every environment variable the backend reads, with its default when
unset or blank. A blank integer or flag value means "use the default",
so copied examples and compose passthroughs can leave entries empty.
Flags take `1` for on and `0` for off. Only the entries an operator is
likely to change appear in `.env.prod.example` and
`.env.staging.example`; the tuning limits below live here only.

### Core and security

| Variable | Default | Notes |
|---|---|---|
| `DJANGO_SECRET_KEY` | development-only value | Required with `DJANGO_DEBUG=0`: a generated secret of at least 32 characters, or the app refuses to start. |
| `DJANGO_DEBUG` | `1` | Set to `0` in production (the prod overlay does). |
| `DJANGO_ALLOWED_HOSTS` | `*` | Comma-separated hostnames. The wildcard is refused with `DJANGO_DEBUG=0`. |
| `DJANGO_BEHIND_TLS_PROXY` | `0` | Set to `1` behind a TLS-terminating proxy so `X-Forwarded-Proto` is trusted. |
| `TRUST_CF_CONNECTING_IP` | `0` | Honour `CF-Connecting-IP` for rate limiting. See section 8. |
| `TRUST_PROXY_FORWARDED_FOR` | `0` (the bundled compose overlays set `1`) | Honour a single-value `X-Forwarded-For` for rate limiting, only behind a proxy that overwrites the header. See section 8. |
| `DJANGO_SECURE_COOKIES` | on when `DJANGO_DEBUG=0` | Secure session/CSRF cookies. Set to `0` only for an http-only deployment. |
| `DJANGO_SECURE_SSL_REDIRECT` | on when `DJANGO_DEBUG=0` | Redirect HTTP to HTTPS. Set to `0` only for an http-only deployment. |
| `DJANGO_HSTS_SECONDS` | `0` with debug on, `31536000` with debug off | HSTS lifetime in seconds, subdomains included while above zero. Set to `0` for an http-only deployment. |
| `DJANGO_HSTS_PRELOAD` | `0` | Adds the HSTS preload directive. Off by default: preload is hard to undo and needs a separate submission. Enable only after that submission. |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Comma-separated browser origins allowed to call the API. Same-origin deployments do not need it. |
| `FRONTEND_URL` | `http://localhost:3000` | Public base URL of the web app, used to build signing, reset, and verification links. |
| `DATABASE_URL` | unset (SQLite file) | Postgres connection URL. The compose stacks set it. |
| `REDIS_URL` | unset (per-process cache) | Shared cache for the rate limiters. Set it whenever more than one API worker runs, or each worker counts separately. |
| `URL_FETCH_ALLOW_PRIVATE` | `0` | Disables the SSRF guard on URL intake. Local development only; never set in production. |
| `URL_RENDER_TIMEOUT_SECONDS` | `60` | Overall bound on rendering a web page to PDF at intake. |
| `ENABLE_E2E_FIXTURES` | `0` | Test stack only: gates the seed command that creates known-password test accounts. Never set in production. |

### Accounts, verification, and rate limits

| Variable | Default | Notes |
|---|---|---|
| `AUTH_TOKEN_MAX_AGE_SECONDS` | `2592000` (30 days) | Absolute session token lifetime from creation, with no sliding renewal. An expired token answers 401 and is deleted; signing in again mints a fresh one. |
| `EMAIL_VERIFICATION_TIMEOUT_SECONDS` | `86400` (24 hours) | How long a signed email verification link stays valid. |
| `EMAIL_VERIFICATION_RESEND_MAX` | `5` | Verification email resends allowed per account inside the window below, then HTTP 429. |
| `EMAIL_VERIFICATION_RESEND_WINDOW_SECONDS` | `3600` | Resend limit window in seconds. |
| `SENDER_VERIFICATION_CODE_TTL_SECONDS` | `900` (15 minutes) | How long an anonymous-sender confirmation code stays valid. |
| `SENDER_VERIFICATION_MAX_ATTEMPTS` | `5` | Wrong confirmation-code guesses allowed before the code is burned. |
| `SENDER_VERIFICATION_REQUEST_MAX` | `5` | Confirmation codes that may be requested per document and sender address inside the window below, then HTTP 429. |
| `SENDER_VERIFICATION_REQUEST_WINDOW_SECONDS` | `3600` | Confirmation-code request limit window in seconds. |
| `LOGIN_MAX_FAILED_ATTEMPTS` | `10` | Failed logins allowed per email plus resolved client address inside the window below, then HTTP 429. |
| `LOGIN_FAILURE_WINDOW_SECONDS` | `900` | Login failure window in seconds. |
| `LOGIN_MAX_FAILED_ATTEMPTS_PER_EMAIL` | `50` | Higher failed-login cap per email across all addresses, inside the same window. |
| `PASSWORD_RESET_MAX_PER_IP_EMAIL` | `5` | Password reset requests allowed per resolved client address plus email inside the window below. |
| `PASSWORD_RESET_MAX_PER_EMAIL` | `10` | Password reset requests allowed per email inside the window below. |
| `PASSWORD_RESET_RATE_WINDOW_SECONDS` | `3600` | Password reset limit window in seconds. |
| `SIGNUP_MAX_PER_IP_EMAIL` | `10` | Signup attempts allowed per resolved client address plus email inside the window below. |
| `SIGNUP_RATE_WINDOW_SECONDS` | `3600` | Signup limit window in seconds. |
| `VERIFY_RATE_LIMIT_ENABLED` | `1` | Public document verification rate limiter (1 per minute, 20 per hour per resolved client address). The end-to-end test stack disables it. |
| `API_KEY_RATE_LIMIT_MINUTE` | `100` | Public API requests allowed per API key per minute, then HTTP 429. |
| `API_KEY_RATE_LIMIT_HOUR` | `5000` | Public API requests allowed per API key per hour, then HTTP 429. |

### Email

| Variable | Default | Notes |
|---|---|---|
| `EMAIL_BACKEND` | console backend | Set to `django.core.mail.backends.smtp.EmailBackend` for real delivery. The console default only logs mail; see the verification note in section 2. |
| `EMAIL_HOST` | blank | SMTP server hostname. |
| `EMAIL_PORT` | `587` | SMTP server port. |
| `EMAIL_HOST_USER` | blank | SMTP username. |
| `EMAIL_HOST_PASSWORD` | blank | SMTP password. |
| `EMAIL_USE_TLS` | `1` | STARTTLS for the SMTP connection. |
| `DEFAULT_FROM_EMAIL` | `SignSeen <hello@getsignseen.com>` | From address for transactional mail. A blank value falls back to the default. |

### Billing and storage

| Variable | Default | Notes |
|---|---|---|
| `STRIPE_SECRET_KEY` | blank | Blank runs free-tier only; billing endpoints answer 503. |
| `STRIPE_PUBLISHABLE_KEY` | blank | Stripe publishable key for checkout. |
| `STRIPE_PRICE_ID` | blank | Legacy monthly Price ID, used when `STRIPE_PRICE_ID_MONTHLY` is blank. |
| `STRIPE_PRICE_ID_MONTHLY` | blank | Monthly premium Price ID. |
| `STRIPE_PRICE_ID_ANNUAL` | blank | Annual premium Price ID. |
| `STRIPE_WEBHOOK_SECRET` | blank | Signing secret for the Stripe webhook endpoint. |
| `BILLING_SUSPENSION_DAYS` | `180` | Days a payment-failed premium account stays suspended before it expires (enforced by `enforce_billing_lifecycle`). |
| `BILLING_PURGE_DAYS` | `180` | Days an expired account's stored documents are kept before they are purged. |
| `PREMIUM_STORAGE_BYTES` | `5368709120` (5 GB) | Premium storage cap in bytes. |

### Sign-in providers, two-step, and webhooks

| Variable | Default | Notes |
|---|---|---|
| `GOOGLE_OAUTH_CLIENT_ID` | blank | Enables Google sign-in. Blank answers 503 on the Google endpoint. The web app takes the same ID as `NEXT_PUBLIC_GOOGLE_CLIENT_ID`. |
| `SSO_ENCRYPTION_KEY` | blank (derived from `DJANGO_SECRET_KEY`) | Fernet key encrypting stored OIDC client secrets. See docs/single-sign-on.md. |
| `SSO_STATE_TTL_SECONDS` | `600` | How long an SSO sign-in attempt may take between redirect and callback. |
| `SSO_HTTP_TIMEOUT_SECONDS` | `10` | Bound on each request to the identity provider (discovery, JWKS, code exchange). |
| `TWO_STEP_CHALLENGE_TTL_SECONDS` | `600` | Lifetime of a two-step sign-in challenge token. See docs/two-step-authentication.md. |
| `TWO_STEP_MAX_CHALLENGE_ATTEMPTS` | `5` | Second-factor attempts allowed per challenge before it is invalidated. |
| `TWO_STEP_MAX_FAILED_ATTEMPTS` | `10` | Failed second-factor attempts allowed per account across challenges before the second factor locks. A successful second factor resets the count; first-factor success does not. See docs/two-step-authentication.md. |
| `TWO_STEP_LOCKOUT_SECONDS` | `900` | How long the second factor stays locked once the failure cap above is reached. Attempts during the lockout answer HTTP 429 and spend nothing. |
| `TWO_STEP_ENCRYPTION_KEY` | blank (derived from `DJANGO_SECRET_KEY`) | Fernet key encrypting stored TOTP secrets. |
| `WEBHOOK_DELIVERY_TIMEOUT` | `5` | Seconds a webhook receiver has to answer an attempt. See docs/webhooks.md. |
| `WEBHOOK_MAX_CONSECUTIVE_FAILURES` | `5` | Failed deliveries in a row before an endpoint is auto-disabled. |
| `WEBHOOK_MAX_ATTEMPTS` | `6` | Total attempts per delivery (1 initial plus retries with backoff). |
| `WEBHOOK_ENCRYPTION_KEY` | blank (derived from `DJANGO_SECRET_KEY`) | Fernet key encrypting stored webhook signing secrets. |
| `WEBHOOK_DELIVERY_ASYNC` | `1` | First delivery attempts run off-request. Set to `0` for synchronous first attempts. |

### Command-only variables

These are read by management commands or the framework, not by the
running API as settings. Do not add them to a deployment environment
expecting a runtime effect.

| Variable | Read by | Notes |
|---|---|---|
| `SSO_CLIENT_SECRET` | `configure_sso_provider` command | One-time input for that command run, as an alternative to `--client-secret`. The stored secret lives encrypted in the database. |
| `SIGNSEEN_API_KEY` | `mcp_server` command | API key for the local MCP server process. See docs/mcp-server.md. |
| `DJANGO_SETTINGS_MODULE` | Django itself | Standard framework variable naming the settings module. The entry points default it to `config.settings`; operators do not set it. |
