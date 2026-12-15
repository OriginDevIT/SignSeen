"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { signup, startCheckout } from "../../lib/api";
import HomeHeader from "../../components/HomeHeader";
import GoogleSignIn from "../../components/GoogleSignIn";
import AutoRenewalAcknowledgment from "../../components/AutoRenewalAcknowledgment";
import PasswordInput from "../../components/PasswordInput";

const card: React.CSSProperties = {
  maxWidth: "36rem",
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

export default function SignupPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // Terms and Privacy acknowledgment (#439): unchecked by default,
  // and no account - password or Google - is created without it.
  const [acknowledged, setAcknowledged] = useState(false);
  // Annual premium is the default selection.
  const [plan, setPlan] = useState<"free" | "monthly" | "annual">("annual");
  // Auto-renewal acknowledgment (#432): unchecked by default, and
  // required before premium payment. The free plan needs none.
  const [renewalAcknowledged, setRenewalAcknowledged] = useState(false);

  // Arriving from a signing done screen ("Create a free account" after
  // leaving an email at completion): pre-fill that email so the new
  // account matches the signer's archive.
  useEffect(() => {
    const param = new URLSearchParams(window.location.search).get("email");
    if (param) setEmail(param);
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      await signup(email.trim(), password, name, acknowledged);
      if (plan === "free") {
        router.push("/dashboard");
        return;
      }
      // Premium: the account now exists, so the authenticated
      // checkout endpoint can start a Stripe session for it. If
      // checkout fails here the account stays free and the sender
      // can upgrade later from the account page.
      try {
        window.location.href = await startCheckout(plan, renewalAcknowledged);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Checkout failed");
        setBusy(false);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Signup failed");
      setBusy(false);
    }
  };

  return (
    <>
      <div style={headerWrap}>
        <HomeHeader />
      </div>
      <main style={card}>
      <h1 style={{ margin: 0 }}>Create an account</h1>
      <p style={{ opacity: 0.6, margin: 0 }}>
        Keep a library of your documents with their status.
      </p>
      <div
        style={{
          display: "flex",
          gap: "0.9rem",
          flexWrap: "wrap",
          alignItems: "stretch",
        }}
      >
        <section
          aria-label="Free plan"
          style={{
            flex: "1 1 13rem",
            border: "1px solid #ccc",
            borderRadius: "0.375rem",
            padding: "0.9rem",
          }}
        >
          <h2 style={{ margin: "0 0 0.5rem", fontSize: "1.05rem" }}>Free</h2>
          <ul style={{ margin: 0, paddingLeft: "1.1rem", lineHeight: 1.55 }}>
            <li>1 document pending at a time</li>
            <li>2 signers per document (the second signer is you)</li>
            <li>100 MB storage</li>
            <li>3 drafts</li>
            <li>Attribution mark on signed documents</li>
          </ul>
        </section>
        <section
          aria-label="Premium plan"
          style={{
            flex: "1 1 13rem",
            border: "1px solid #2563eb",
            borderRadius: "0.375rem",
            padding: "0.9rem",
          }}
        >
          <h2 style={{ margin: "0 0 0.5rem", fontSize: "1.05rem" }}>Premium</h2>
          <ul style={{ margin: 0, paddingLeft: "1.1rem", lineHeight: 1.55 }}>
            <li>20 signers per document, sequential or parallel</li>
            <li>5 GB storage</li>
            <li>10 drafts</li>
            <li>Photo-required signing</li>
            <li>Custom branding</li>
            <li>Signing alerts and tracking</li>
            <li>No attribution mark</li>
          </ul>
        </section>
      </div>
      <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}>
        <input
          type="email"
          required
          placeholder="Email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          style={input}
        />
        <input
          type="text"
          placeholder="Name (optional)"
          autoComplete="name"
          maxLength={120}
          value={name}
          onChange={(e) => setName(e.target.value)}
          style={input}
        />
        <PasswordInput
          required
          minLength={10}
          placeholder="Password (10+ characters)"
          value={password}
          onChange={setPassword}
          style={input}
        />
        {error && <p style={{ color: "#b91c1c", margin: 0 }}>{error}</p>}
        <fieldset
          style={{
            border: "1px solid #ccc",
            borderRadius: "0.375rem",
            padding: "0.7rem",
            display: "flex",
            flexDirection: "column",
            gap: "0.5rem",
          }}
        >
          <legend style={{ padding: "0 0.3rem", fontWeight: 600 }}>
            Choose a plan
          </legend>
          <label style={{ display: "flex", gap: "0.5rem", cursor: "pointer" }}>
            <input
              type="radio"
              name="plan"
              checked={plan === "free"}
              onChange={() => setPlan("free")}
            />
            Free
          </label>
          <label style={{ display: "flex", gap: "0.5rem", cursor: "pointer" }}>
            <input
              type="radio"
              name="plan"
              checked={plan === "annual"}
              onChange={() => setPlan("annual")}
            />
            Premium - $50/year (16.67% discount)
          </label>
          <label style={{ display: "flex", gap: "0.5rem", cursor: "pointer" }}>
            <input
              type="radio"
              name="plan"
              checked={plan === "monthly"}
              onChange={() => setPlan("monthly")}
            />
            Premium - $5/month
          </label>
        </fieldset>
        {plan !== "free" && (
          <AutoRenewalAcknowledgment
            plan={plan}
            checked={renewalAcknowledged}
            onChange={setRenewalAcknowledged}
          />
        )}
        <label
          style={{
            display: "flex",
            gap: "0.5rem",
            cursor: "pointer",
            fontSize: "0.9rem",
            alignItems: "flex-start",
          }}
        >
          <input
            type="checkbox"
            checked={acknowledged}
            onChange={(e) => setAcknowledged(e.target.checked)}
            style={{ marginTop: "0.2rem" }}
          />
          <span>
            I agree to the <a href="/terms">Terms of Service</a> and{" "}
            <a href="/privacy">Privacy Policy</a>.
          </span>
        </label>
        <button
          type="submit"
          disabled={
            busy ||
            !acknowledged ||
            (plan !== "free" && !renewalAcknowledged)
          }
          style={{
            ...button,
            opacity:
              busy || !acknowledged || (plan !== "free" && !renewalAcknowledged)
                ? 0.45
                : 1,
            cursor:
              busy || !acknowledged || (plan !== "free" && !renewalAcknowledged)
                ? "not-allowed"
                : "pointer",
          }}
        >
          {busy
            ? "Creating…"
            : plan === "free"
              ? "Create account"
              : "Create account and continue to payment"}
        </button>
      </form>
      {(!acknowledged || (plan !== "free" && !renewalAcknowledged)) && (
        <p style={{ fontSize: "0.85rem", opacity: 0.65, margin: 0 }}>
          {!acknowledged && plan !== "free" && !renewalAcknowledged
            ? "Check the auto-renewal box and the Terms of Service and Privacy Policy box above to create an account, including with Google."
            : !acknowledged
              ? "Check the Terms of Service and Privacy Policy box above to create an account, including with Google."
              : "Check the auto-renewal box above to continue to payment."}
        </p>
      )}
      {acknowledged && (
        <GoogleSignIn
          onError={setError}
          termsPrivacyAcknowledged={acknowledged}
        />
      )}
      <p style={{ fontSize: "0.9rem", opacity: 0.7, margin: 0 }}>
        Already have one? <a href="/login">Log in</a>
      </p>
    </main>
  </>
  );
}
