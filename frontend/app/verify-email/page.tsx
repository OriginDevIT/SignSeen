"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { verifyEmail } from "../../lib/api";
import HomeHeader from "../../components/HomeHeader";

const card: React.CSSProperties = {
  maxWidth: "24rem",
  margin: "4rem auto",
  padding: "2rem",
  display: "flex",
  flexDirection: "column",
  gap: "0.9rem",
};

const headerWrap: React.CSSProperties = {
  maxWidth: "62rem",
  margin: "0 auto",
  padding: "0 1.25rem",
};

/** Landing page for the emailed verification link (#309): the uid
 * and signed token ride in the query string, verification runs on
 * load, and the result links on to sign-in. */
export default function VerifyEmailPage() {
  const [state, setState] = useState<"working" | "done" | "failed">(
    "working"
  );
  const [error, setError] = useState("");

  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const uid = q.get("uid") || "";
    const token = q.get("token") || "";
    if (!uid || !token) {
      setState("failed");
      setError("This verification link is incomplete.");
      return;
    }
    verifyEmail(uid, token)
      .then(() => setState("done"))
      .catch((err) => {
        setState("failed");
        setError(
          err instanceof Error ? err.message : "Verification failed"
        );
      });
  }, []);

  return (
    <>
      <div style={headerWrap}>
        <HomeHeader />
      </div>
      <main style={card}>
        <h1 style={{ margin: 0 }}>Verify email</h1>
        {state === "working" && <p style={{ margin: 0 }}>Verifying…</p>}
        {state === "done" && (
          <>
            <p style={{ margin: 0 }}>Your email address is verified.</p>
            <Link href="/dashboard">Go to your dashboard</Link>
          </>
        )}
        {state === "failed" && (
          <>
            <p style={{ color: "#b91c1c", margin: 0 }}>{error}</p>
            <p style={{ margin: 0 }}>
              Sign in and request a new verification email, or{" "}
              <Link href="/login">go to sign-in</Link>.
            </p>
          </>
        )}
      </main>
    </>
  );
}
