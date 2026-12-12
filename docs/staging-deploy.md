# Staging deployment (GCP)

A real-URL test rig for SignSeen: same compose stack as local dev, plus
Caddy for automatic HTTPS. This is a **staging** box, not production -
data is ephemeral and the web/API run dev servers.

## What you need

- A GCP project with billing enabled (the VM below fits the free tier).
- DNS control for `getsignseen.com` (one A record).

## 1. Create the VM

GCP Console → Compute Engine → Create instance:

- Name: `signseen-staging`
- Region/zone: `us-central1-a` (free-tier eligible)
- Machine type: `e2-micro` (2 shared vCPU, 1 GB RAM - free tier)
- Boot disk: 30 GB balanced (free tier covers 30 GB)
- Firewall: check **Allow HTTP traffic** and **Allow HTTPS traffic**

Note: 1 GB RAM is tight with LibreOffice + Next.js + Postgres. Fine for
testing; if it's sluggish, bump to `e2-small` (~$13/mo).

## 2. Point DNS at it

Add an A record: `staging.getsignseen.com` → the VM's external IP.
(Use a different hostname here only if you change `DOMAIN` in
`.env.staging`. An existing `.env.staging` that still sets the legacy
`STAGING_DOMAIN` name keeps working: the staging overlay falls back
to it when `DOMAIN` is unset.)

## 3. Prepare the VM

SSH in and install Docker + git:

```bash
sudo apt-get update && sudo apt-get install -y git
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
# log out and back in so the docker group applies
```

Clone and check out the code:

```bash
git clone https://github.com/OriginDevIT/SignSeen.git
cd SignSeen
git checkout main
```

## 4. Configure

```bash
cp .env.staging.example .env.staging
python3 -c "import secrets; print(secrets.token_urlsafe(50))"
# paste the output as DJANGO_SECRET_KEY in .env.staging
```

## 5. Launch

```bash
docker compose -f docker-compose.yml -f docker-compose.staging.yml \
  --env-file .env.staging up --build -d
```

First build takes a while (LibreOffice layer). Then:

- `https://staging.getsignseen.com` → web app
- `https://staging.getsignseen.com/api/health/` → API check

Caddy provisions the Let's Encrypt certificate automatically on first
request (DNS must already resolve).

The staging overlay requires Docker Compose v2.24 or newer (it uses
the `!reset` merge tag; the install above gets the current release -
check with `docker compose version`). Only Caddy (80/443) is
reachable from outside the VM: the overlay drops the development
stack's published API (8000), web (3000), and Postgres (5432) ports
in the merged configuration, and Mailpit binds loopback only. Verify
with `docker compose -f docker-compose.yml -f
docker-compose.staging.yml --env-file .env.staging config` - only
caddy lists published 80/443, mailpit lists `127.0.0.1` bindings, and
api/web/db have no ports entry. No GCP firewall rules are needed
beyond HTTP/HTTPS (and SSH).

## 6. Run the manual tests

Follow `docs/manual-test-script.md`, replacing `localhost` URLs with the
staging hostname. Phone testing works with no LAN tricks - you're on a
real domain.

## Mail on staging (Mailpit)

Staging never sends real email. The compose stack runs Mailpit: every
message the app sends (signer invites, sealed copies, password resets,
verification links) is captured on the box. Mailpit keeps the 500 most
recent messages by default.

Mailpit binds `127.0.0.1` only (UI 8025, SMTP 1025) - captured mail
carries live signing and verification links, so it is never exposed
on the VM's public address and needs no GCP firewall rule. Reach the
UI through an SSH tunnel from your workstation:

```bash
ssh -L 8025:127.0.0.1:8025 <user>@<staging-server-ip>
# then open http://localhost:8025
```

Only the API container talks to SMTP 1025, over the compose network.

To use a real SMTP account on staging instead, set `EMAIL_BACKEND`,
`EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`,
and `EMAIL_USE_TLS` in `.env.staging` and redeploy.

## Cloudflare (optional)

Staging works with DNS pointing straight at the VM, with no
Cloudflare in front: Caddy terminates TLS and overwrites
`X-Forwarded-For` with the direct peer address for `/api/*`
requests, and the staging overlay sets
`TRUST_PROXY_FORWARDED_FOR=1` by default so the API honours that
single value for rate limiting and each client gets its own
bucket. With Cloudflare proxying DNS, Caddy instead copies
Cloudflare's `CF-Connecting-IP` (the real client address) into
`X-Forwarded-For`, and `TRUST_CF_CONNECTING_IP=1` must be set in
`.env.staging` for the API to honour that header for rate
limiting (leave it unset without Cloudflare). The API-side
behavior of each setup, including the firewall requirement that
makes `CF-Connecting-IP` trustworthy, is described in
`docs/self-hosting.md`, section 8.

## Caveats (staging, not prod)

- **Ephemeral data**: uploads, signed PDFs, and the database live on the
  VM's disk / Docker volumes. A rebuild or `down -v` wipes them.
- **Dev servers**: both API (`runserver`) and web (`next dev`) run in dev
  mode. Production gets gunicorn + `next build`/`next start` later.
- **Cost**: ~$0 on the free tier (e2-micro, 30 GB disk, minimal egress).
- **Updates**: `git pull && docker compose ... up --build -d` redeploys.
