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
  converters are the hungry part) with Docker + Docker Compose v2.
- A DNS name pointing at the host (Caddy gets a Let's Encrypt
  certificate for it automatically; ports 80 and 443 must be reachable).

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
| `EMAIL_*` | An SMTP account for signed-copy delivery and password resets. Without it, mail is logged to the API console and **signers will not receive copies**. |
| `STRIPE_*` | Optional. Leave blank to run free-tier only. For premium: a secret key, a publishable key, one Price ID per plan (monthly/annual), and a webhook signing secret - register the webhook endpoint `https://<DOMAIN>/api/billing/webhook/` in the Stripe dashboard. |
| `GOOGLE_OAUTH_CLIENT_ID` / `NEXT_PUBLIC_GOOGLE_CLIENT_ID` | Optional Google sign-in (same client ID in both). |
| `NEXT_PUBLIC_GHL_CHAT_WIDGET_ID` | Optional GoHighLevel support-chat widget. |
| `PREMIUM_STORAGE_BYTES` | Premium storage cap (default 5 GB). |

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
# Webhook retries: failed deliveries retry with backoff (docs/webhooks.md)
* * * * * cd /path/to/SignSeen && docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod exec -T api python manage.py process_webhook_retries
```

### Announcing a terms change

The Terms promise account holders are emailed at least 14 days before
material changes take effect. When new terms are posted, run this once
from the host (not on a schedule) with the new version — the "last
updated" date — and the date the new terms take effect, at least 14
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
the API trusting its `X-Forwarded-Proto`. With `DJANGO_DEBUG=0` the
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
  Caddy sets `X-Forwarded-For` to the direct peer address, which is
  the client address. Leave `TRUST_CF_CONNECTING_IP` unset (the
  default is off): the API ignores any `CF-Connecting-IP` header a
  client sends, so a forged header cannot choose a rate-limit
  bucket.
- **With Cloudflare** (DNS proxied through Cloudflare): Cloudflare
  overwrites `CF-Connecting-IP` with the real client address, and
  Caddy copies that value into `X-Forwarded-For` for `/api/*`
  requests. Set `TRUST_CF_CONNECTING_IP=1` in `.env.prod` (or
  `.env.staging`) so the API honours the header, and set the
  Cloudflare SSL/TLS mode to Full (Strict) so the
  Cloudflare-to-origin leg stays encrypted and certificate-checked.
  Without the flag, a Cloudflare deployment's rate limits key on
  the proxy peer address and all clients share one bucket per
  limiter.

How the API uses client addresses: every rate limiter - login
failures, signup, password reset, email verification resend, and
the public verification limiter - resolves the client address
through one helper (`backend/apps/core/client_ip.py`). It returns
`CF-Connecting-IP` only when `TRUST_CF_CONNECTING_IP=1`; otherwise
it returns the peer address of the connection the API receives.
Behind Caddy that peer address is the Caddy container, so a
deployment without Cloudflare (or a Cloudflare deployment that
forgot the flag) shares one bucket across clients for the
address-keyed part of each limit; the per-email caps still apply
per account. It never trusts `X-Forwarded-For`, which a client can
seed.

Trust boundary: `CF-Connecting-IP` is only meaningful when the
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
