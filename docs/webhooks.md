# Webhooks

SignSeen can notify your system whenever a document event happens,
so you do not have to poll the public API for status. Register an
endpoint URL, choose the events it receives, and every delivery is
signed with HMAC so you can verify it came from SignSeen and reject
replays.

## Setup

Manage endpoints from the account page (Webhooks section) or with the
management API, under your web login - never under an API key, so a
leaked key cannot register an endpoint that receives your document
events:

- `GET /api/auth/webhooks/` - list endpoints
- `POST /api/auth/webhooks/` - create one: `{"url", "events"}`
- `GET /api/auth/webhooks/{endpoint_id}/` - detail
- `PATCH /api/auth/webhooks/{endpoint_id}/` - change the URL,
  events, or `is_active`
- `DELETE /api/auth/webhooks/{endpoint_id}/` - delete it
- `POST /api/auth/webhooks/{endpoint_id}/rotate/` - rotate the
  signing secret
- `GET /api/auth/webhooks/{endpoint_id}/deliveries/` - the delivery
  log, newest first

Rules:

- The URL must be `https` and must point to a public address:
  hosts resolving to private, loopback, or link-local (cloud
  metadata) addresses are rejected at registration and refused
  again at delivery time. `http` to a loopback host (`localhost`,
  `127.0.0.1`) works only when the deployment sets
  `URL_FETCH_ALLOW_PRIVATE=1` for local development - never in
  production. A host that does not resolve yet may register;
  deliveries fail with a generic error until its DNS points at a
  public address. URLs carrying credentials
  (`https://user:pass@...`) are rejected, and receivers must
  answer directly - redirects are not followed.
- `events` is a list of event types below. Omit it to subscribe to
  every event; an empty list is rejected.
- At most 10 active endpoints per account.
- Creation and rotation return the signing secret (`secret`) once -
  copy it now. It is never returned again, and only its encrypted
  form is stored server-side. The list/detail payloads carry the
  `secret_prefix` (the first 12 characters, e.g. `whsec_abc123`)
  for identification.

## Events

| Event | When it fires |
| --- | --- |
| `document.sent` | A draft is sent for signature (web or public API). |
| `document.viewed` | A signer opens their signing link for the first time. |
| `document.signed` | A signer submits their signature. Fires once per signer. |
| `document.completed` | The last signer signs and the document seals. |
| `document.declined` | A signer declines to sign (their session expires). |
| `document.expired` | A session passes its expiry (nightly cleanup), or a stale pending document expires. |

A document cancelled by its sender emits no webhook event: there
is no subscriber-visible state change beyond the cancel itself,
which the sender initiated.

Anonymous ownerless documents emit no webhook events at all.
Endpoints belong to an account, and an anonymous send has no
account, so there is no endpoint to deliver to - every event
above fires only for documents owned by an account. A sender who
needs webhook notifications must send from an account (web
dashboard or public API), not as an anonymous one-off send.

## Payload

Every delivery POSTs one JSON object. It carries the event type,
the document id, every signer's status, and timestamps - and never
a signing link, a session token, a draft token, or a secret:

```json
{
  "id": "3f8a2c1e-0000-4000-8000-000000000000",
  "type": "document.signed",
  "created_at": "2026-12-10T14:03:22.123456+00:00",
  "document_id": "9b1d4f2a-0000-4000-8000-000000000000",
  "document_title": "NDA - Acme Corp",
  "document_status": "pending",
  "sender_email": "sender@example.com",
  "signer": {
    "id": "7c2e9b10-0000-4000-8000-000000000000",
    "name": "Jane",
    "email": "jane@example.com",
    "status": "signed",
    "signed_at": "2026-12-10T14:03:22.100000+00:00"
  },
  "signers": [
    {
      "id": "7c2e9b10-0000-4000-8000-000000000000",
      "name": "Jane",
      "email": "jane@example.com",
      "status": "signed",
      "signed_at": "2026-12-10T14:03:22.100000+00:00"
    }
  ]
}
```

- `id` is the event id: one event id per emitted event, shared
  across every endpoint it was delivered to. Use it to deduplicate
  - a retried delivery carries the same `id`.
- `signer` is the signer the event is about (the viewer, the
  signer, the decliner, the expired session), or `null` for
  document-level events (`document.sent`, and a stale document
  expiring).
- `signers` is every signer on the document, in signing order,
  with their current status.
- `document.declined` adds a `reason` field (the signer's reason,
  when they gave one).

## Verifying a delivery

Every delivery carries these headers:

- `X-SignSeen-Signature: t=<unix timestamp>,v1=<hex HMAC-SHA256>`
- `X-SignSeen-Timestamp: <unix timestamp>`
- `X-SignSeen-Event: <event type>`

The signature is HMAC-SHA256 of `"<timestamp>.<raw JSON body>"`,
keyed with the endpoint's signing secret (`whsec_...`). Verify it
before trusting the payload, and reject deliveries whose timestamp
is more than 5 minutes old - a valid signature on a stale delivery
is a replay.

Python:

```python
import hashlib, hmac, time

def verify(secret: str, body: bytes, signature: str, timestamp: str) -> bool:
    parts = dict(item.split("=", 1) for item in signature.split(","))
    if parts.get("t") != timestamp:
        return False
    if abs(time.time() - int(timestamp)) > 300:
        return False
    expected = hmac.new(
        secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, parts.get("v1", ""))
```

Node:

```js
import { createHmac, timingSafeEqual } from "node:crypto";

function verify(secret, body, signature, timestamp) {
  const parts = Object.fromEntries(
    signature.split(",").map((item) => item.split("=", 2)),
  );
  if (parts.t !== timestamp) return false;
  if (Math.abs(Date.now() / 1000 - Number(timestamp)) > 300) return false;
  const expected = createHmac("sha256", secret)
    .update(`${timestamp}.`)
    .update(body)
    .digest("hex");
  return timingSafeEqual(Buffer.from(expected), Buffer.from(parts.v1 ?? ""));
}
```

Notes:

- Verify against the raw request body bytes, before JSON parsing.
- Compare with a constant-time comparison (`hmac.compare_digest`
  / `timingSafeEqual`).
- Return 2xx only after the payload verifies and is stored. A
  delivery that fails verification should answer 400 - never 2xx,
  so a forged delivery is visible in the log as failed.

## Retries and auto-disable

A receiver answers 2xx and the delivery is done. Anything else -
an error status, a timeout (5 seconds), a connection failure - is
a failure: the delivery stays pending and is retried with backoff
after 1 minute, 5 minutes, 15 minutes, 1 hour, and 6 hours (6
attempts total, then the delivery is final as failed). Retries run
through the `process_webhook_retries` management command, which a
deployment runs on a schedule (e.g. every minute):

```cron
* * * * * cd /app && python manage.py process_webhook_retries
```

Every attempt is logged: the delivery log (account page, or
`GET /api/auth/webhooks/{endpoint_id}/deliveries/`) shows the
event, the payload that was sent, the status, the attempt count,
the next attempt time, and the last failure. The recorded failure
is a generic category (HTTP status, redirect refused, timeout,
TLS failure, unresolvable host, connection failure, non-public
address) - raw transport errors stay in the server log.

An endpoint whose deliveries fail 5 times in a row is
auto-disabled: it stops receiving new events, and its pending
deliveries wait until the account re-enables it (PATCH
`is_active: true`, which also resets the failure count). Check the
delivery log before re-enabling - the receiver usually needs a
fix first.

## Rotating a secret

`POST /api/auth/webhooks/{endpoint_id}/rotate/` mints a fresh
secret and returns it once. Deliveries signed with the old secret
stop verifying immediately, so update the receiver with the new
secret before rotating, or accept a short window of rejected
deliveries while you deploy it. The endpoint's URL, events, and
delivery history are untouched by rotation.

## Self-hosting notes

- Signing secrets are stored Fernet-encrypted under a server-side
  key: `WEBHOOK_ENCRYPTION_KEY` (a Fernet key of its own) when
  set, otherwise a key derived from `SECRET_KEY`. Rotating either
  key orphans stored secrets - rotate each endpoint's secret
  afterwards to recover.
- Delivery settings are env-overridable: `WEBHOOK_DELIVERY_TIMEOUT`
  (seconds, default 5), `WEBHOOK_MAX_CONSECUTIVE_FAILURES`
  (default 5), `WEBHOOK_MAX_ATTEMPTS` (default 6),
  `WEBHOOK_DELIVERY_ASYNC` (default on).
- The first delivery attempt runs off-request in a daemon thread
  when the event happens, so a healthy receiver learns about an
  event immediately and a slow or dead receiver never stalls the
  signing ceremony that emitted it. Threads are per-process and
  best-effort: if the process exits before an attempt runs, the
  delivery stays pending and due, and the retry command picks it
  up. `WEBHOOK_DELIVERY_ASYNC=0` restores synchronous first
  attempts.
- The retry schedule is the deployment's job, and it is also the
  durability backstop for first attempts: without a cron entry
  for `process_webhook_retries` (every minute), failed or
  never-attempted deliveries stay pending.

The management endpoints are documented in
[docs/openapi.yaml](openapi.yaml) under the Webhooks tag.
