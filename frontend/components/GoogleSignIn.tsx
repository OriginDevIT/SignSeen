"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { completeTwoStepLogin, loginWithGoogle } from "../lib/api";

/** Google Identity Services, loaded from Google's CDN at runtime.
 * Minimal surface: just what initialize/renderButton need. */
interface GoogleIdentity {
  accounts: {
    id: {
      initialize: (config: {
        client_id: string;
        callback: (response: { credential?: string }) => void;
      }) => void;
      renderButton: (parent: HTMLElement, options: Record<string, string>) => void;
    };
  };
}

declare global {
  interface Window {
    google?: GoogleIdentity;
  }
}

const CLIENT_ID = process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID;
const SCRIPT_SRC = "https://accounts.google.com/gsi/client";

/**
 * "Sign in with Google" button for the login/signup pages.
 *
 * Renders nothing when NEXT_PUBLIC_GOOGLE_CLIENT_ID is unset (password
 * flow untouched) or when the Google script fails to load - the
 * integration must never break the password form.
 */
export default function GoogleSignIn({
  onError,
  termsPrivacyAcknowledged = false,
}: {
  onError?: (message: string) => void;
  /** Signup acknowledgment (#439), forwarded to the server; a
   * first Google sign-in creates no account without it. */
  termsPrivacyAcknowledged?: boolean;
}) {
  // The GIS callback is registered once; read the latest
  // acknowledgment through a ref so checking the box after the
  // button renders still counts.
  const acknowledgedRef = useRef(termsPrivacyAcknowledged);
  acknowledgedRef.current = termsPrivacyAcknowledged;
  const router = useRouter();
  const containerRef = useRef<HTMLDivElement>(null);
  const startedRef = useRef(false);
  const [failed, setFailed] = useState(false);
  // Second step of sign-in for a two-step account (#264): Google
  // verifies the first factor, the challenge token is redeemed here
  // with a TOTP code (or a recovery code).
  const [challengeToken, setChallengeToken] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [useRecoveryCode, setUseRecoveryCode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [localError, setLocalError] = useState("");

  const submitSecondStep = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!challengeToken) return;
    setLocalError("");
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
      setLocalError(
        err instanceof Error ? err.message : "Verification failed"
      );
      setBusy(false);
    }
  };

  useEffect(() => {
    if (!CLIENT_ID || startedRef.current) return;
    startedRef.current = true;

    const init = () => {
      const google = window.google;
      const container = containerRef.current;
      if (!google || !container) {
        setFailed(true);
        return;
      }
      google.accounts.id.initialize({
        client_id: CLIENT_ID,
        callback: (response) => {
          if (!response.credential) {
            onError?.("Google sign-in was cancelled.");
            return;
          }
          loginWithGoogle(response.credential, acknowledgedRef.current)
            .then((result) => {
              if ("two_step_required" in result) {
                setChallengeToken(result.challenge_token);
              } else {
                router.push("/dashboard");
              }
            })
            .catch((err) =>
              onError?.(
                err instanceof Error ? err.message : "Google sign-in failed"
              )
            );
        },
      });
      google.accounts.id.renderButton(container, {
        theme: "outline",
        size: "large",
        width: "320",
        text: "continue_with",
      });
    };

    if (window.google) {
      init();
      return;
    }
    const script = document.createElement("script");
    script.src = SCRIPT_SRC;
    script.async = true;
    script.defer = true;
    script.onload = init;
    script.onerror = () => setFailed(true);
    document.head.appendChild(script);
    // The script element stays in <head> for the page's lifetime; pages
    // are short-lived auth screens and duplicate loads are idempotent
    // for the GIS client.
  }, [router, onError]);

  if (!CLIENT_ID || failed) return null;

  if (challengeToken) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}>
        <p style={{ opacity: 0.6, margin: 0, fontSize: "0.9rem" }}>
          Two-step authentication is on for this account. Enter the code
          from your authenticator app.
        </p>
        <form
          onSubmit={submitSecondStep}
          style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}
        >
          <input
            type="text"
            required
            placeholder={useRecoveryCode ? "Recovery code" : "6-digit code"}
            autoComplete="one-time-code"
            inputMode={useRecoveryCode ? "text" : "numeric"}
            value={code}
            onChange={(e) => setCode(e.target.value)}
            style={{
              padding: "0.7rem",
              fontSize: "1rem",
              border: "1px solid #ccc",
              borderRadius: "0.375rem",
              width: "100%",
              boxSizing: "border-box",
            }}
          />
          {localError && (
            <p style={{ color: "#b91c1c", margin: 0 }}>{localError}</p>
          )}
          <button
            type="submit"
            disabled={busy}
            style={{
              padding: "0.8rem",
              fontSize: "1.05rem",
              border: "none",
              borderRadius: "0.375rem",
              background: "#2563eb",
              color: "#fff",
              cursor: "pointer",
            }}
          >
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
              setLocalError("");
            }}
          >
            {useRecoveryCode
              ? "Use an authenticator code instead"
              : "Lost your authenticator? Use a recovery code"}
          </a>
        </p>
      </div>
    );
  }

  return (
    <div>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: "0.75rem",
          margin: "0.25rem 0 0.75rem",
          opacity: 0.55,
          fontSize: "0.85rem",
        }}
      >
        <span style={{ flex: 1, borderTop: "1px solid #ddd" }} />
        or
        <span style={{ flex: 1, borderTop: "1px solid #ddd" }} />
      </div>
      <div
        ref={containerRef}
        style={{ display: "flex", justifyContent: "center", minHeight: 44 }}
      />
    </div>
  );
}
