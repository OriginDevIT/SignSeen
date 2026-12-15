# Embedded signing

A host application can present the SignSeen signing ceremony inside
its own page, without redirecting the signer away - an iframe
pointing at the signer's own signing link, rendered chromeless.
The ceremony inside the frame is the same ceremony as the full
signing page: field completion, signature, witness photo where the
sender required it, the pre-signing Terms/Privacy assent,
electronic-signing consent and 18+ confirmation, separate photo
consent, audit trail, and sealed output.
Nothing is rebuilt for the embed; the frame only drops the
surrounding site chrome (header, continue-on-your-phone QR, account
upsell) and reports progress to the host page.

## Getting the embed URL

The embed URL is the signer's own signing link, rendered in embed
mode:

```
https://getsignseen.com/embed/s/<signer-token>
```

The host obtains that link the same way it does today - from the
email sent to the signer, or from the dashboard's signing links.
The public API never exposes signing links or session tokens, so
there is no API call that mints an embed URL. One embed URL serves
one signer on one document; a multi-signer document gets one embed
URL per signer, each from that signer's own link.

Self-hosted: replace `getsignseen.com` with the frontend origin.

## Integration

### Raw iframe

```html
<iframe
  src="https://getsignseen.com/embed/s/<signer-token>?parent=https://app.example.com"
  title="Sign document"
  allow="camera"
  style="width: 100%; border: 0; height: 720px"
></iframe>
<script>
  window.addEventListener("message", (event) => {
    if (event.origin !== "https://getsignseen.com") return;
    const data = event.data;
    if (!data || typeof data.type !== "string") return;
    if (data.type === "signseen:signed") {
      console.log("signed, document final:", data.document_final);
    }
    if (data.type === "signseen:error") {
      console.error("embed error:", data.message);
    }
  });
</script>
```

`allow="camera"` is required for the witness-photo step: the front
camera cannot start inside a frame without it. Without the
attribute the photo step falls back to a continue-on-your-phone QR.
The frame needs a secure context (https) for camera access, like
any page using `getUserMedia`.

### Loader script

`https://getsignseen.com/embed.js` exposes `SignSeenEmbed.create`
and wires the iframe and the listener for you:

```html
<div id="signseen-embed"></div>
<script src="https://getsignseen.com/embed.js"></script>
<script>
  SignSeenEmbed.create({
    container: document.getElementById("signseen-embed"),
    src: "https://getsignseen.com/embed/s/<signer-token>?parent=https://app.example.com",
    origin: "https://getsignseen.com",
    onReady: () => console.log("ceremony loaded"),
    onStep: (event) => console.log("step:", event.step),
    onSigned: (event) => console.log("signed:", event),
    onError: (event) => console.error("embed error:", event.message),
  });
</script>
```

Options: `container` (required), `src` (required), `origin`
(required - messages from any other origin are dropped),
`onReady` / `onStep` / `onSigned` / `onError` / `onEvent`
callbacks, `height` (initial height in px, default 720),
`autoResize` (default true - follow `signseen:resize` events),
`title` (iframe title, default "Sign document"). `create`
returns `{ iframe, destroy() }`; `destroy()` removes the listener
and the iframe.

Serve the loader from the SignSeen host itself, so the loader and
the iframe share one origin to trust.

## Sizing

- Minimum width 360px; the ceremony is a single-column flow that
  scales down to a phone-width frame. Below 360px the field pads
  and the signature pad get cramped - use a full-width frame on
  small screens instead.
- Height: start at 720px. The frame posts `signseen:resize` with
  its content height on every step change; the loader follows it
  automatically (never below 480px). A raw-iframe host should do
  the same: set the iframe height from the event.
- The document pages inside the ceremony scale to the frame width;
  the signer scrolls inside the frame when a document is long.

## Events

Every event is posted with `window.parent.postMessage` to the
`parent` query parameter, which must be a bare https origin (http
is accepted only for localhost development). Without a valid
`parent` origin, no event is delivered - events are never posted
to `*`. Hosts must check `event.origin` against the SignSeen
origin before trusting a message - the loader does this for you.

| Event | Payload | When it fires |
| --- | --- | --- |
| `signseen:ready` | - | The session loaded and the ceremony is showing. |
| `signseen:step` | `{ step }` | The ceremony moved to a new step: `intro`, `sign`, `photo`, `submitting`, `done`, `waiting`, `unavailable`. |
| `signseen:signed` | `{ document_final, audit_seal, chain_valid }` | The signer submitted. `document_final` is false while other signers still have to sign; the document seals only once everyone has signed. `audit_seal` is the hash of the sealing event when the document is final, else of the submission event. |
| `signseen:error` | `{ message }` | The session could not load, or the submission failed. |
| `signseen:resize` | `{ height }` | Posted with every step change, so the host can size the iframe. |

No event carries the signing token, a signing link, another
signer's data, or account data - only the ceremony's public
outcome. A host that needs the sealed PDF or the audit trail after
signing uses the dashboard, the public API (sealed download,
signer status), or webhooks - not the embed events.

## Failure handling

- **Expired, signed, or revoked link**: the frame shows "This link
  is no longer active" and posts `signseen:error`. Ask the sender
  for a new link; the host cannot revive one.
- **Not the signer's turn yet** (sequential signing): the frame
  shows "This link isn't active yet" and posts the `waiting` step.
  The link activates when the earlier signer signs - the host can
  keep the frame mounted and let the signer check back, or close it
  and re-open it later.
- **Submission failure** (network, server error): the frame shows
  the error and returns to the photo step with the signer's work
  intact; it posts `signseen:error`. The signer retries from there.
- **Camera unavailable**: the photo step offers the
  continue-on-your-phone QR, which opens the signer's full signing
  link on their phone. If they finish there, the frame learns about
  it and posts `signseen:signed` like a local submit.
- **Signer closes the frame mid-ceremony**: nothing is submitted.
  The session stays pending and the same link resumes the ceremony.
- **Host page reloads**: the ceremony restarts from the intro step
  for a pending session; completed fields are not stored until the
  signer submits.

## Security

- The embed route can be framed by any https site. Its
  `frame-ancestors` policy is `https:` (plus http localhost for
  development), with no allowlist of host origins - any host
  application can embed its signers' ceremonies without
  registering first, and that also means there is no framing
  check standing between a stolen signer link and a hostile
  page. Anyone who obtains a signer's link can present that
  signer's ceremony, framed inside a page of their choosing,
  and try to get the signer to sign there. The ceremony itself
  still shows the real document and sender, and events still go
  only to the `parent` origin named in the URL - but the page
  around the frame is whatever the holder of the link built.
  Treat a signing link as a credential for that signer: send it
  only to the signer, only over channels the signer controls,
  never publish it, never put it in a page other people can
  read, and do not reuse one signer's link for another signer.
  If a link may have leaked, cancel the document through the
  public API and send a new one, so the old link stops working.
- The iframe URL carries one signer's token, and the host page
  already holds that signer's link - embedding it discloses nothing
  new. The session API returns `token` and `signing_url` as null
  for every session except the sender-as-signer session, and never
  returns another session's data, so a host embedding one signer
  cannot learn another signer's link or token from the embed.
- Events are addressed to the `parent` origin only, and `parent`
  must be an https origin (http localhost for development).
  Without a valid `parent`, no event is delivered. Check
  `event.origin` on receipt.
- The frame makes the same token-scoped API calls as the full
  signing page and nothing else. It never asks the host for
  credentials, and the host must never put its own API key or
  sender credentials in a page that embeds a signing ceremony.
- The embed is a signing surface, not a sending surface: creating
  documents and sending links stays in the dashboard or the
  API-key-authenticated public API.
