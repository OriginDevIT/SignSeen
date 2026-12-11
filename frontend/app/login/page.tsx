"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { completeTwoStepLogin, login } from "../../lib/api";
import HomeHeader from "../../components/HomeHeader";
import GoogleSignIn from "../../components/GoogleSignIn";
import SsoSignIn from "../../components/SsoSignIn";
import PasswordInput from "../../components/PasswordInput";

const card: React.CSSProperties = {
  maxWidth: "24rem",
  margin: "4rem auto",
  padding: "2rem",
  display: "flex",
  flexDirection: "column",
  gap: "0.9rem",
};

// The shared header needs a wide container: inside the 24rem form
// card its navigation wraps to two lines (#200).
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

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // Second step of sign-in for a two-step account (#264): the
  // challenge token from the password step, redeemed with a TOTP
  // code (or a recovery code) from the authenticator app.
  const [challengeToken, setChallengeToken] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [useRecoveryCode, setUseRecoveryCode] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const result = await login(email.trim(), password);
      if ("two_step_required" in result) {
        setChallengeToken(result.challenge_token);
      } else {
        router.push("/dashboard");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
  };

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
      <h1 style={{ margin: 0 }}>Log in</h1>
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
            <a
              href="#"
              onClick={(e) => {
                e.preventDefault();
                setChallengeToken(null);
                setCode("");
                setError("");
              }}
            >
              Back to password
            </a>
          </p>
        </>
      ) : (
        <>
      <p style={{ opacity: 0.6, margin: 0 }}>
        Accounts are for senders who keep a document library. Signers never
        need one.
      </p>
      <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}>
        <input
          type="email"
          required
          placeholder="Email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          style={input}
        />
        <PasswordInput
          required
          placeholder="Password"
          value={password}
          onChange={setPassword}
          style={input}
        />
        {error && <p style={{ color: "#b91c1c", margin: 0 }}>{error}</p>}
        <button type="submit" disabled={busy} style={button}>
          {busy ? "Logging in…" : "Log in"}
        </button>
      </form>
      <GoogleSignIn onError={setError} />
      <SsoSignIn />
      <p style={{ fontSize: "0.9rem", opacity: 0.7, margin: 0 }}>
        <a href="/reset-password">Forgot your password?</a>
        {" · "}
        <a href="/signup">Create an account</a>
      </p>
        </>
      )}
    </main>
  </>
  );
}
