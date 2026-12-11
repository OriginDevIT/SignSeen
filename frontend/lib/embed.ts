/**
 * Embedded signing (#262): the postMessage protocol between the
 * embed ceremony (`/embed/s/<token>`) and its host page.
 *
 * The iframe is the ceremony: the host page never sees the signing
 * token, any other signer's link, or account data. Events carry only
 * the ceremony's public outcome - the step, and on completion the
 * audit seal and whether the document is final. The token stays in
 * the iframe URL, where the host already had it (the host is the
 * party that holds the signer's own signing link).
 *
 * Hosts verify `event.origin` against the SignSeen origin before
 * trusting a message, and pass their own origin as the embed URL's
 * `parent` parameter so events are addressed to them alone. The
 * `parent` value must be an https origin (http only for localhost
 * development), and events are never posted to `*`: without a valid
 * parent origin, no event is delivered.
 */

export const EMBED_EVENT_PREFIX = "signseen:";

export type EmbedEvent =
  | { type: "signseen:ready" }
  | { type: "signseen:step"; step: string }
  | {
      type: "signseen:signed";
      document_final: boolean;
      audit_seal: string;
      chain_valid: boolean;
    }
  | { type: "signseen:error"; message: string }
  | { type: "signseen:resize"; height: number };

export type EmbedEventType = EmbedEvent["type"];

/** Build the URL a host page embeds for one signer's session.
 * `parentOrigin` (e.g. `https://app.example.com`) scopes event
 * delivery to that origin. An invalid parent origin (anything but a
 * bare https origin, or http localhost for development) is omitted,
 * and no events are delivered without a valid one. */
export function buildEmbedUrl(
  baseUrl: string,
  token: string,
  parentOrigin?: string
): string {
  const url = `${baseUrl.replace(/\/$/, "")}/embed/s/${encodeURIComponent(token)}`;
  if (isValidParentOrigin(parentOrigin)) {
    return `${url}?parent=${encodeURIComponent(parentOrigin as string)}`;
  }
  return url;
}

const LOCALHOST_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);

/** True when `value` is a bare https origin - scheme and host only,
 * no credentials, path, query, or fragment. Plain http is accepted
 * only for localhost development origins. */
export function isValidParentOrigin(value: string | null | undefined): boolean {
  if (!value) return false;
  try {
    const url = new URL(value);
    if (url.origin !== value) return false;
    if (url.protocol === "https:") return true;
    return url.protocol === "http:" && LOCALHOST_HOSTS.has(url.hostname);
  } catch {
    return false;
  }
}

/** The host origin the embed page should address events to: the
 * `parent` query parameter when it is a valid origin, else null
 * (no event is delivered). Guarded for SSR, where there is no
 * location to read. */
export function getEmbedParentOrigin(): string | null {
  if (typeof window === "undefined") return null;
  const parent = new URLSearchParams(window.location.search).get("parent");
  return isValidParentOrigin(parent) ? parent : null;
}

/** Parse an incoming `message` event payload into a typed embed
 * event, or null when it is not one. Hosts use this after checking
 * `event.origin`. */
export function parseEmbedMessage(data: unknown): EmbedEvent | null {
  if (typeof data !== "object" || data === null) return null;
  const obj = data as Record<string, unknown>;
  if (typeof obj.type !== "string") return null;
  switch (obj.type) {
    case "signseen:ready":
      return { type: "signseen:ready" };
    case "signseen:step":
      return typeof obj.step === "string"
        ? { type: "signseen:step", step: obj.step }
        : null;
    case "signseen:signed":
      return typeof obj.document_final === "boolean" &&
        typeof obj.audit_seal === "string" &&
        typeof obj.chain_valid === "boolean"
        ? {
            type: "signseen:signed",
            document_final: obj.document_final,
            audit_seal: obj.audit_seal,
            chain_valid: obj.chain_valid,
          }
        : null;
    case "signseen:error":
      return typeof obj.message === "string"
        ? { type: "signseen:error", message: obj.message }
        : null;
    case "signseen:resize":
      return typeof obj.height === "number"
        ? { type: "signseen:resize", height: obj.height }
        : null;
    default:
      return null;
  }
}

/** Post one embed event to the parent window, addressed to a
 * validated parent origin only - never `*`, never an unvalidated
 * value. No-op on the server and when not framed. Returns false
 * when nothing was posted. */
export function postEmbedEvent(
  event: EmbedEvent,
  targetOrigin: string | null | undefined
): boolean {
  if (typeof window === "undefined") return false;
  if (!isValidParentOrigin(targetOrigin)) return false;
  try {
    window.parent.postMessage(event, targetOrigin as string);
    return true;
  } catch {
    return false;
  }
}

export type EmbedEventHandler = (event: EmbedEvent) => void;

/** Host-side listener: calls `handler` for embed events arriving
 * from `origin` only. Returns an unsubscribe function. Hosts that
 * cannot import this module copy the same two checks - origin, then
 * `parseEmbedMessage` - into their own listener. */
export function listenForEmbedEvents(
  origin: string,
  handler: EmbedEventHandler
): () => void {
  const onMessage = (event: MessageEvent) => {
    if (event.origin !== origin) return;
    const parsed = parseEmbedMessage(event.data);
    if (parsed) handler(parsed);
  };
  window.addEventListener("message", onMessage);
  return () => window.removeEventListener("message", onMessage);
}
