"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { completeTwoStepLogin, setAuthToken } from "../../../lib/api";
import HomeHeader from "../../../components/HomeHeader";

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

const input: React.CSSProperties = {
  padding: "0.7rem",
  fontSize: "1rem",
  border: "1px solid #ccc",
  borderRadius: "0.375rem",
  width: "100%",
  boxSizing: "border-box",
};

const button: React.CSSProperties = {
  padding: "0.8rem",
  fontSize: "1.05rem",
  border: "none",
  borderRadius: "0.375rem",
  background: "#2563eb",
  color: "#fff",
  cursor: "pointer",
};

/**
 * Landing page for the single sign-on callback (#263).
 *
 * The backend redirects here after the identity provider answers,
 * carrying one URL-fragment parameter (#334): a session token
 * (sign-in done), a two-step challenge token (the account has
 * two-step on - the code form below redeems it, like the password
 * login page), or an error message (the provider refused, or the
 * answer could not be verified). The fragment is read once and
 * cleared from history immediately, so the token never sits in
 * the address bar or a history entry. The token is stored exactly
 * like any other login and never shown on the page.
 */
export default function SsoCallbackPage() {
  const router = useRouter();
  const [challengeToken, setChallengeToken] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [code, setCode] = useState("");
  const [useRecoveryCode, setUseRecoveryCode] = useState(false);
  const [busy, setBusy] = useState(false);

  const processed = useRef(false);

  useEffect(() => {
    // Read the fragment exactly once: it is cleared below, so a
    // second effect run would see an empty fragment and overwrite
    // the real result with the generic error.
    if (processed.current) return;
    processed.current = true;
    const params = new URLSearchParams(
      window.location.hash.replace(/^#/, "")
    );
    window.history.replaceState(null, "", window.location.pathname);
    const token = params.get("token");
    if (token) {
      setAuthToken(token);
      router.push("/dashboard");
      return;
    }
    const challenge = params.get("challenge_token");
    if (challenge) {
      setChallengeToken(challenge);
      return;
    }
    setError(
      params.get("error") ||
        "Single sign-on did not complete - try signing in again."
    );
  }, [router]);

  const submitSecondStep = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!challengeToken) return;
    setError("");
    setBusy(true);
    try {
      await completeTwoStepLogin(
        challengeToken,
        useRecoveryCode
          ? { recovery_code: code.trim() }
          : { code: code.trim() }
      );
      router.push("/dashboard");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Verification failed");
      setBusy(false);
    }
  };

  return (
    <>
      <div style={headerWrap}>
        <HomeHeader />
      </div>
      <main style={card}>
        <h1 style={{ margin: 0 }}>Single sign-on</h1>
        {challengeToken ? (
          <>
            <p style={{ opacity: 0.6, margin: 0 }}>
              Two-step authentication is on for this account. Enter the
              code from your authenticator app.
            </p>
            <form
              onSubmit={submitSecondStep}
              style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}
            >
              <input
                type="text"
                required
                placeholder={
                  useRecoveryCode ? "Recovery code" : "6-digit code"
                }
                autoComplete="one-time-code"
                inputMode={useRecoveryCode ? "text" : "numeric"}
                value={code}
                onChange={(e) => setCode(e.target.value)}
                style={input}
              />
              {error && <p style={{ color: "#b91c1c", margin: 0 }}>{error}</p>}
              <button type="submit" disabled={busy} style={button}>
                {busy ? "Verifying…" : "Verify and log in"}
              </button>
            </form>
            <p style={{ fontSize: "0.9rem", opacity: 0.7, margin: 0 }}>
              <a
                href="#"
                onClick={(e) => {
                  e.preventDefault();
                  setUseRecoveryCode(!useRecoveryCode);
                  setCode("");
                  setError("");
                }}
              >
                {useRecoveryCode
                  ? "Use an authenticator code instead"
                  : "Lost your authenticator? Use a recovery code"}
              </a>
              {" · "}
              <a href="/login">Back to log in</a>
            </p>
          </>
        ) : error ? (
          <>
            <p style={{ color: "#b91c1c", margin: 0 }}>{error}</p>
            <p style={{ fontSize: "0.9rem", opacity: 0.7, margin: 0 }}>
              <a href="/login">Back to log in</a>
            </p>
          </>
        ) : (
          <p style={{ opacity: 0.6, margin: 0 }}>Signing you in…</p>
        )}
      </main>
    </>
  );
}
