"use client";

import { useEffect, useState } from "react";
import { getAuthToken } from "../lib/api";

/** Landing-page header (#89): Log in / Create account for visitors,
 * Dashboard for a signed-in sender. The token is read after mount
 * only: reading it during render makes the server render the logged-out
 * links while the client renders Dashboard, which fails hydration
 * (#91). Until the account check settles after mount, no auth links
 * render at all (#201): the first render must not show the signed-out
 * links to a signed-in sender, even briefly.
 *
 * Shared site navigation (#163): the Send a document link renders on
 * every page that uses this header, so the verify page and any later
 * page get the same navigation from this one component. There is no
 * separate Home link (#164): the SignSeen wordmark itself links home.
 */
export default function HomeHeader() {
  const [signedIn, setSignedIn] = useState(false);
  const [accountChecked, setAccountChecked] = useState(false);

  useEffect(() => {
    setSignedIn(getAuthToken() !== null);
    setAccountChecked(true);
  }, []);

  return (
    <header
      style={{
        display: "flex",
        justifyContent: "space-between",
        alignItems: "center",
        flexWrap: "wrap",
        gap: "0.5rem 1rem",
        padding: "1rem 0 0",
      }}
    >
      <a
        href="/"
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: "0.5rem",
          fontWeight: 800,
          fontSize: "1.25rem",
          color: "#111827",
          textDecoration: "none",
        }}
      >
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/logo.svg" alt="" width={36} height={36} />
        SignSeen
      </a>
      <nav style={{ display: "flex", gap: "1rem", alignItems: "center" }}>
        <a href="/send" style={{ color: "#111827" }}>
          Send a document
        </a>
        {accountChecked ? (
          signedIn ? (
            <a href="/dashboard" style={{ color: "#111827", fontWeight: 600 }}>
              Dashboard
            </a>
          ) : (
            <>
              <a href="/login" style={{ color: "#111827" }}>
                Log in
              </a>
              <a href="/signup" style={{ color: "#111827", fontWeight: 600 }}>
                Create account
              </a>
            </>
          )
        ) : null}
      </nav>
    </header>
  );
}
