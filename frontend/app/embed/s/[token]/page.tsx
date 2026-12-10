"use client";

import { useParams } from "next/navigation";
import SigningCeremony from "../../../../components/SigningCeremony";

/** Embedded signing (#262): the same ceremony as `/s/[token]`,
 * chromeless for an iframe on a host page - no site header, no
 * continue-on-your-phone QR, no account upsell - reporting its
 * progress to the parent window with `signseen:*` events (see
 * `docs/embedded-signing.md` and `frontend/lib/embed.ts`).
 *
 * The ceremony guarantees are unchanged: field completion, witness
 * photo where required, consent, audit trail, sealed output. The
 * iframe URL carries this signer's own signing token - the host
 * page already holds that link - and the session API never exposes
 * another signer's token or link, so nothing leaks across signers.
 *
 * Camera access inside the frame needs `allow="camera"` on the
 * host's iframe (see the docs); without it the witness-photo step
 * falls back to the continue-on-your-phone QR. */
export default function EmbedSignPage() {
  const params = useParams();
  const token = params.token as string;

  return <SigningCeremony token={token} embedded />;
}
