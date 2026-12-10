"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { QRCodeSVG } from "qrcode.react";
import {
  confirmTwoStepSetup,
  deleteAccount,
  disableTwoStep,
  myAccount,
  regenerateRecoveryCodes,
  startTwoStepSetup,
  updateAccountName,
  type TwoStepSetup,
} from "../../lib/api";
import HomeHeader from "../../components/HomeHeader";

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

const dangerButton: React.CSSProperties = {
  ...button,
  background: "#b91c1c",
};

const ghostButton: React.CSSProperties = {
  ...button,
  background: "#fff",
  color: "#111",
  border: "1px solid #ccc",
};

const label: React.CSSProperties = {
  fontSize: "0.9rem",
  fontWeight: 600,
  marginBottom: "-0.4rem",
};

export default function ProfilePage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirmClose, setConfirmClose] = useState(false);
  const [closing, setClosing] = useState(false);
  const [closeError, setCloseError] = useState("");
  // Two-step authentication (#264).
  const [twoStepEnabled, setTwoStepEnabled] = useState(false);
  const [setup, setSetup] = useState<TwoStepSetup | null>(null);
  const [confirmCode, setConfirmCode] = useState("");
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);
  const [codesCopied, setCodesCopied] = useState(false);
  const [twoStepError, setTwoStepError] = useState("");
  const [twoStepBusy, setTwoStepBusy] = useState(false);
  const [disableCode, setDisableCode] = useState("");
  const [disableUseRecovery, setDisableUseRecovery] = useState(false);
  const [confirmDisable, setConfirmDisable] = useState(false);
  const [regenCode, setRegenCode] = useState("");
  const [showRegen, setShowRegen] = useState(false);

  useEffect(() => {
    myAccount()
      .then((account) => {
        setEmail(account.email);
        setName(account.name ?? "");
        setTwoStepEnabled(account.two_step_enabled);
      })
      .catch(() => {
        setError("Log in to view your account.");
      })
      .finally(() => setLoading(false));
  }, []);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setSaved(false);
    setBusy(true);
    try {
      const account = await updateAccountName(name.trim());
      setName(account.name ?? "");
      setSaved(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save your name");
    } finally {
      setBusy(false);
    }
  };

  const closeAccount = async () => {
    setCloseError("");
    setClosing(true);
    try {
      await deleteAccount();
      router.push("/");
    } catch (err) {
      setCloseError(
        err instanceof Error ? err.message : "Could not close your account"
      );
      setClosing(false);
    }
  };

  const startSetup = async () => {
    setTwoStepError("");
    setTwoStepBusy(true);
    try {
      setSetup(await startTwoStepSetup());
    } catch (err) {
      setTwoStepError(
        err instanceof Error ? err.message : "Could not start setup"
      );
    } finally {
      setTwoStepBusy(false);
    }
  };

  const confirmSetup = async (e: React.FormEvent) => {
    e.preventDefault();
    setTwoStepError("");
    setTwoStepBusy(true);
    try {
      const { recovery_codes } = await confirmTwoStepSetup(confirmCode.trim());
      setRecoveryCodes(recovery_codes);
      setCodesCopied(false);
      setTwoStepEnabled(true);
      setConfirmCode("");
    } catch (err) {
      setTwoStepError(
        err instanceof Error ? err.message : "Could not confirm setup"
      );
    } finally {
      setTwoStepBusy(false);
    }
  };

  const copyRecoveryCodes = async () => {
    if (!recoveryCodes) return;
    try {
      await navigator.clipboard.writeText(recoveryCodes.join("\n"));
      setCodesCopied(true);
    } catch {
      // Clipboard unavailable - the codes are still on screen to copy by hand.
    }
  };

  const disable = async (e: React.FormEvent) => {
    e.preventDefault();
    setTwoStepError("");
    setTwoStepBusy(true);
    try {
      await disableTwoStep(
        disableUseRecovery
          ? { recovery_code: disableCode.trim() }
          : { code: disableCode.trim() }
      );
      setTwoStepEnabled(false);
      setSetup(null);
      setConfirmDisable(false);
      setDisableCode("");
    } catch (err) {
      setTwoStepError(
        err instanceof Error ? err.message : "Could not disable two-step"
      );
    } finally {
      setTwoStepBusy(false);
    }
  };

  const regenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    setTwoStepError("");
    setTwoStepBusy(true);
    try {
      const { recovery_codes } = await regenerateRecoveryCodes(
        regenCode.trim()
      );
      setRecoveryCodes(recovery_codes);
      setCodesCopied(false);
      setRegenCode("");
      setShowRegen(false);
    } catch (err) {
      setTwoStepError(
        err instanceof Error ? err.message : "Could not regenerate codes"
      );
    } finally {
      setTwoStepBusy(false);
    }
  };

  return (
    <>
      <div style={headerWrap}>
        <HomeHeader />
      </div>
      <main style={card}>
      <h1 style={{ margin: 0 }}>Account</h1>
      {loading ? (
        <p style={{ opacity: 0.6, margin: 0 }}>Loading…</p>
      ) : error && !email ? (
        <p style={{ margin: 0 }}>
          {error} <a href="/login">Log in</a>
        </p>
      ) : (
        <form
          onSubmit={save}
          style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}
        >
          <p style={{ opacity: 0.6, margin: 0 }}>{email}</p>
          <label htmlFor="profile-name" style={label}>
            Name
          </label>
          <input
            id="profile-name"
            type="text"
            placeholder="Your name"
            autoComplete="name"
            maxLength={120}
            value={name}
            onChange={(e) => setName(e.target.value)}
            style={input}
          />
          <p style={{ opacity: 0.6, margin: 0, fontSize: "0.9rem" }}>
            Your name is shown as the sender where you sign a document
            yourself.
          </p>
          {error && <p style={{ color: "#b91c1c", margin: 0 }}>{error}</p>}
          {saved && (
            <p style={{ color: "#15803d", margin: 0 }}>Name saved.</p>
          )}
          <button type="submit" disabled={busy} style={button}>
            {busy ? "Saving…" : "Save name"}
          </button>
        </form>
      )}
      {!loading && email && (
        <div
          style={{
            borderTop: "1px solid #e5e5e5",
            paddingTop: "1rem",
            display: "flex",
            flexDirection: "column",
            gap: "0.9rem",
          }}
        >
          <h2 style={{ margin: 0, fontSize: "1.1rem" }}>
            Two-step authentication
          </h2>
          {recoveryCodes ? (
            <>
              <p style={{ opacity: 0.6, margin: 0, fontSize: "0.9rem" }}>
                Save these recovery codes somewhere safe. Each works once,
                for signing in or disabling two-step if you lose your
                authenticator - and they are never shown again.
              </p>
              <div
                style={{
                  fontFamily: "monospace",
                  fontSize: "0.95rem",
                  display: "grid",
                  gridTemplateColumns: "1fr 1fr",
                  gap: "0.3rem 1rem",
                }}
              >
                {recoveryCodes.map((code) => (
                  <span key={code}>{code}</span>
                ))}
              </div>
              <button type="button" onClick={copyRecoveryCodes} style={ghostButton}>
                {codesCopied ? "Copied." : "Copy recovery codes"}
              </button>
              <button
                type="button"
                onClick={() => setRecoveryCodes(null)}
                style={button}
              >
                I saved my recovery codes
              </button>
            </>
          ) : twoStepEnabled ? (
            <>
              <p style={{ opacity: 0.6, margin: 0, fontSize: "0.9rem" }}>
                On - signing in asks for a code from your authenticator
                app. Keep your recovery codes somewhere safe; without
                them, a lost authenticator locks you out.
              </p>
              {showRegen ? (
                <form
                  onSubmit={regenerate}
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    gap: "0.9rem",
                  }}
                >
                  <label htmlFor="regen-code" style={label}>
                    Authenticator code
                  </label>
                  <input
                    id="regen-code"
                    type="text"
                    required
                    placeholder="6-digit code"
                    autoComplete="one-time-code"
                    inputMode="numeric"
                    value={regenCode}
                    onChange={(e) => setRegenCode(e.target.value)}
                    style={input}
                  />
                  <p style={{ opacity: 0.6, margin: 0, fontSize: "0.9rem" }}>
                    This replaces your current recovery codes - the old
                    ones stop working.
                  </p>
                  <button type="submit" disabled={twoStepBusy} style={button}>
                    {twoStepBusy
                      ? "Generating…"
                      : "Generate new recovery codes"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setShowRegen(false)}
                    disabled={twoStepBusy}
                    style={ghostButton}
                  >
                    Cancel
                  </button>
                </form>
              ) : (
                <button
                  type="button"
                  onClick={() => setShowRegen(true)}
                  style={ghostButton}
                >
                  Generate new recovery codes
                </button>
              )}
              {confirmDisable ? (
                <form
                  onSubmit={disable}
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    gap: "0.9rem",
                  }}
                >
                  <label htmlFor="disable-code" style={label}>
                    {disableUseRecovery
                      ? "Recovery code"
                      : "Authenticator code"}
                  </label>
                  <input
                    id="disable-code"
                    type="text"
                    required
                    placeholder={
                      disableUseRecovery ? "Recovery code" : "6-digit code"
                    }
                    autoComplete="one-time-code"
                    inputMode={disableUseRecovery ? "text" : "numeric"}
                    value={disableCode}
                    onChange={(e) => setDisableCode(e.target.value)}
                    style={input}
                  />
                  <p style={{ opacity: 0.6, margin: 0, fontSize: "0.9rem" }}>
                    Disabling needs the second factor itself, so a stolen
                    session cannot strip it.
                  </p>
                  <button type="submit" disabled={twoStepBusy} style={dangerButton}>
                    {twoStepBusy ? "Disabling…" : "Confirm disable two-step"}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setConfirmDisable(false);
                      setDisableCode("");
                    }}
                    disabled={twoStepBusy}
                    style={ghostButton}
                  >
                    Cancel
                  </button>
                  <p style={{ fontSize: "0.9rem", opacity: 0.7, margin: 0 }}>
                    <a
                      href="#"
                      onClick={(e) => {
                        e.preventDefault();
                        setDisableUseRecovery(!disableUseRecovery);
                        setDisableCode("");
                      }}
                    >
                      {disableUseRecovery
                        ? "Use an authenticator code instead"
                        : "Lost your authenticator? Use a recovery code"}
                    </a>
                  </p>
                </form>
              ) : (
                <button
                  type="button"
                  onClick={() => setConfirmDisable(true)}
                  style={dangerButton}
                >
                  Disable two-step
                </button>
              )}
            </>
          ) : setup ? (
            <>
              <p style={{ opacity: 0.6, margin: 0, fontSize: "0.9rem" }}>
                Scan this code with your authenticator app (Google
                Authenticator, Authy, 1Password, or any TOTP app), then
                enter the code it shows to finish setup.
              </p>
              <div style={{ display: "flex", justifyContent: "center" }}>
                <QRCodeSVG
                  value={setup.otpauth_url}
                  size={160}
                  style={{ width: "160px", height: "160px", display: "block" }}
                />
              </div>
              <p style={{ opacity: 0.6, margin: 0, fontSize: "0.9rem" }}>
                Or enter this secret by hand:{" "}
                <code style={{ wordBreak: "break-all" }}>{setup.secret}</code>
              </p>
              <form
                onSubmit={confirmSetup}
                style={{
                  display: "flex",
                  flexDirection: "column",
                  gap: "0.9rem",
                }}
              >
                <label htmlFor="confirm-code" style={label}>
                  Code from your authenticator app
                </label>
                <input
                  id="confirm-code"
                  type="text"
                  required
                  placeholder="6-digit code"
                  autoComplete="one-time-code"
                  inputMode="numeric"
                  value={confirmCode}
                  onChange={(e) => setConfirmCode(e.target.value)}
                  style={input}
                />
                <button type="submit" disabled={twoStepBusy} style={button}>
                  {twoStepBusy ? "Confirming…" : "Confirm and enable"}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setSetup(null);
                    setConfirmCode("");
                  }}
                  disabled={twoStepBusy}
                  style={ghostButton}
                >
                  Cancel setup
                </button>
              </form>
            </>
          ) : (
            <>
              <p style={{ opacity: 0.6, margin: 0, fontSize: "0.9rem" }}>
                Add a second step to sign-in: after your password (or
                Google), you enter a code from an authenticator app on
                your phone. Accounts without it sign in exactly as
                before.
              </p>
              <button
                type="button"
                onClick={startSetup}
                disabled={twoStepBusy}
                style={button}
              >
                {twoStepBusy ? "Starting…" : "Set up two-step authentication"}
              </button>
            </>
          )}
          {twoStepError && (
            <p style={{ color: "#b91c1c", margin: 0 }}>{twoStepError}</p>
          )}
        </div>
      )}
      {!loading && email && (
        <div
          style={{
            borderTop: "1px solid #e5e5e5",
            paddingTop: "1rem",
            display: "flex",
            flexDirection: "column",
            gap: "0.9rem",
          }}
        >
          <h2 style={{ margin: 0, fontSize: "1.1rem" }}>Close account</h2>
          <p style={{ opacity: 0.6, margin: 0, fontSize: "0.9rem" }}>
            Closing your account permanently removes your account, your
            documents, and their files. This cannot be undone.
          </p>
          {confirmClose ? (
            <>
              <p style={{ margin: 0, fontSize: "0.9rem" }}>
                Close your account? Your documents and files will be
                permanently removed.
              </p>
              <button
                type="button"
                onClick={closeAccount}
                disabled={closing}
                style={dangerButton}
              >
                {closing ? "Closing…" : "Confirm close account"}
              </button>
              <button
                type="button"
                onClick={() => setConfirmClose(false)}
                disabled={closing}
                style={ghostButton}
              >
                Cancel
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={() => setConfirmClose(true)}
              style={dangerButton}
            >
              Close account
            </button>
          )}
          {closeError && (
            <p style={{ color: "#b91c1c", margin: 0 }}>{closeError}</p>
          )}
        </div>
      )}
      <p style={{ fontSize: "0.9rem", opacity: 0.7, margin: 0 }}>
        <a href="/dashboard">Back to dashboard</a>
      </p>
    </main>
  </>
  );
}
