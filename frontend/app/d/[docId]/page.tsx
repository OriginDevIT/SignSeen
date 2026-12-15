"use client";

import { use, useEffect, useState } from "react";
import HomeHeader from "../../../components/HomeHeader";
import SigningLinkPanel from "../../../components/SigningLinkPanel";
import {
  getDocument,
  getDocumentReminders,
  getDraftToken,
  mediaUrl,
  setRemindersEnabled,
  VERIFY_REASON_TEXT,
  verifyStoredDocument,
  type DocumentInfo,
  type DocumentReminders,
  type VerifyVerdict,
} from "../../../lib/api";

const page: React.CSSProperties = {
  maxWidth: "40rem",
  margin: "0 auto",
  padding: "2rem 1rem",
  display: "flex",
  flexDirection: "column",
  gap: "1rem",
};

const card: React.CSSProperties = {
  border: "1px solid #e5e7eb",
  borderRadius: "0.5rem",
  padding: "1.25rem",
};

const button: React.CSSProperties = {
  padding: "0.7rem 1.2rem",
  fontSize: "1rem",
  border: "none",
  borderRadius: "0.375rem",
  background: "#2563eb",
  color: "#fff",
  cursor: "pointer",
  textDecoration: "none",
  display: "inline-block",
};

export default function TrackDocumentPage({
  params,
}: {
  params: Promise<{ docId: string }>;
}) {
  const { docId } = use(params);
  const [doc, setDoc] = useState<DocumentInfo | null>(null);
  const [error, setError] = useState("");
  const [verdict, setVerdict] = useState<VerifyVerdict | null>(null);
  const [verifying, setVerifying] = useState(false);
  const [verifyError, setVerifyError] = useState("");
  // Reminder history (#266): sender-only - the endpoint 403s for
  // everyone else, so the section renders only when the fetch
  // succeeds, and the switch only while the document is pending.
  const [reminders, setReminders] = useState<DocumentReminders | null>(null);
  const [remindersError, setRemindersError] = useState("");

  useEffect(() => {
    // Present the stored draft token (#308): the anonymous sender
    // keeps signed download access on the tracking page.
    getDocument(docId, getDraftToken(docId))
      .then(setDoc)
      .catch((err) => setError(err instanceof Error ? err.message : "Not found"));
    getDocumentReminders(docId, getDraftToken(docId))
      .then(setReminders)
      .catch(() => {});
  }, [docId]);

  async function handleRemindersToggle(enabled: boolean) {
    setRemindersError("");
    try {
      const updated = await setRemindersEnabled(
        docId,
        enabled,
        getDraftToken(docId)
      );
      setReminders((prev) =>
        prev ? { ...prev, reminders_enabled: updated.reminders_enabled } : prev
      );
    } catch (err) {
      setRemindersError(
        err instanceof Error ? err.message : "Could not change reminders"
      );
    }
  }

  async function handleVerify() {
    setVerifyError("");
    setVerdict(null);
    setVerifying(true);
    try {
      setVerdict(await verifyStoredDocument(docId));
    } catch (err) {
      setVerifyError(
        err instanceof Error ? err.message : "Verification failed"
      );
    } finally {
      setVerifying(false);
    }
  }

  if (error) {
    // Generic unavailable state (#433): a bare tracking link shows
    // no title, status, dates, or signer details, and the raw API
    // error is not rendered.
    return (
      <main style={page}>
        <HomeHeader />
        <h1>Document unavailable</h1>
        <p style={{ opacity: 0.6 }}>
          Tracking details are available to the sender only. Sign in
          as the sender, or open this page in the browser used to
          send the document.
        </p>
      </main>
    );
  }
  if (!doc) {
    return (
      <main style={page}>
        <HomeHeader />
        <p>Loading…</p>
      </main>
    );
  }

  const signedUrl = mediaUrl(doc.signed_file);

  return (
    <main style={page}>
      <HomeHeader />
      <h1 style={{ margin: 0 }}>{doc.title}</h1>
      <div style={card}>
        <div style={{ display: "flex", gap: "1.5rem", flexWrap: "wrap" }}>
          <div>
            <div style={{ fontSize: "0.8rem", opacity: 0.6 }}>Status</div>
            <div style={{ fontWeight: 600 }}>{doc.status}</div>
          </div>
          {doc.sender_email && (
            <div>
              <div style={{ fontSize: "0.8rem", opacity: 0.6 }}>Sent by</div>
              <div>{doc.sender_email}</div>
            </div>
          )}
          <div>
            <div style={{ fontSize: "0.8rem", opacity: 0.6 }}>Created</div>
            <div>{new Date(doc.created_at).toLocaleString()}</div>
          </div>
          {doc.signing_deadline && (
            <div>
              <div style={{ fontSize: "0.8rem", opacity: 0.6 }}>
                Signing deadline
              </div>
              <div>{new Date(doc.signing_deadline).toLocaleDateString()}</div>
            </div>
          )}
        </div>
        {doc.status === "pending" && doc.signing_url && (
          <SigningLinkPanel signingUrl={doc.signing_url} />
        )}
        {doc.status === "signed" && signedUrl && (
          <>
            <div
              style={{
                display: "flex",
                gap: "0.75rem",
                flexWrap: "wrap",
                marginTop: "1.25rem",
              }}
            >
              <a href={signedUrl} download style={button}>
                Download signed PDF
              </a>
              <button
                type="button"
                onClick={handleVerify}
                disabled={verifying}
                style={{
                  ...button,
                  background: "#fff",
                  color: "#1f2937",
                  border: "1px solid #d1d5db",
                }}
              >
                {verifying ? "Verifying…" : "Verify this document"}
              </button>
            </div>
            {verdict && verdict.valid && (
              <div
                style={{
                  marginTop: "1rem",
                  border: "1px solid #16a34a",
                  background: "#f0fdf4",
                  borderRadius: "0.5rem",
                  padding: "0.75rem 1rem",
                }}
              >
                <div style={{ fontWeight: 600 }}>
                  Valid - this is a genuine document sealed by SignSeen.
                </div>
                <div style={{ fontSize: "0.9rem", opacity: 0.8 }}>
                  Signed{" "}
                  {verdict.signed_at
                    ? new Date(verdict.signed_at).toLocaleString()
                    : ""}
                  {verdict.signer_count
                    ? ` · ${verdict.signer_count} signer${
                        verdict.signer_count === 1 ? "" : "s"
                      }`
                    : ""}
                </div>
              </div>
            )}
            {verdict && !verdict.valid && (
              <div
                style={{
                  marginTop: "1rem",
                  border: "1px solid #b91c1c",
                  background: "#fef2f2",
                  borderRadius: "0.5rem",
                  padding: "0.75rem 1rem",
                }}
              >
                <div style={{ fontWeight: 600 }}>
                  Invalid - this file could not be verified as a document
                  sealed by SignSeen.
                </div>
                <div style={{ fontSize: "0.9rem" }}>
                  {verdict.reason
                    ? VERIFY_REASON_TEXT[verdict.reason]
                    : "This file could not be verified."}
                </div>
              </div>
            )}
            {verifyError && (
              <p role="alert" style={{ margin: "1rem 0 0" }}>
                {verifyError}
              </p>
            )}
          </>
        )}
      </div>
      {reminders && (
        <div style={card}>
          <div style={{ fontWeight: 600, marginBottom: "0.75rem" }}>
            Reminders
          </div>
          {doc.status === "pending" && (
            <label
              style={{
                display: "flex",
                gap: "0.5rem",
                alignItems: "flex-start",
                fontSize: "0.95rem",
                cursor: "pointer",
                marginBottom: "0.75rem",
              }}
            >
              <input
                type="checkbox"
                checked={reminders.reminders_enabled}
                onChange={(e) => handleRemindersToggle(e.target.checked)}
                style={{ marginTop: "0.2rem" }}
              />
              <span>
                Send automatic reminders{" "}
                <span style={{ opacity: 0.6 }}>
                  (pending signers are reminded 7, 3, and 1 days before
                  the deadline)
                </span>
              </span>
            </label>
          )}
          {remindersError && (
            <p role="alert" style={{ margin: "0 0 0.75rem" }}>
              {remindersError}
            </p>
          )}
          {reminders.reminders.length === 0 ? (
            <p style={{ margin: 0, opacity: 0.7 }}>
              No reminders sent yet.
            </p>
          ) : (
            <div
              style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}
            >
              {reminders.reminders.map((r) => (
                <div
                  key={r.id}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    gap: "1rem",
                  }}
                >
                  <span>
                    {r.milestone === "7d"
                      ? "7 days before"
                      : r.milestone === "3d"
                        ? "3 days before"
                        : "1 day before"}{" "}
                    - {r.signer_name || r.sent_to}
                  </span>
                  <span style={{ opacity: 0.7 }}>
                    {new Date(r.sent_at).toLocaleString()}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
      {doc.sessions && doc.sessions.length > 0 && (
        <div style={card}>
          <div style={{ fontWeight: 600, marginBottom: "0.75rem" }}>Signers</div>
          <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
            {doc.sessions.map((s) => (
              <div
                key={s.id ?? s.order}
                style={{ display: "flex", justifyContent: "space-between", gap: "1rem" }}
              >
                <span>
                  {s.order + 1}. {s.signer_name || s.signer_email || "Signer"}
                </span>
                <span style={{ opacity: 0.7 }}>
                  {s.status}
                  {s.status === "signed" && s.signed_at
                    ? ` - ${new Date(s.signed_at).toLocaleString()}`
                    : ""}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
      <p
        style={{
          display: "flex",
          gap: "1rem",
          alignItems: "center",
          flexWrap: "wrap",
          margin: 0,
        }}
      >
        <a href="/dashboard">View in dashboard</a>
        <a
          href="/send"
          style={{
            padding: "0.6rem 0.9rem",
            borderRadius: 8,
            border: "1px solid #d1d5db",
            background: "#fff",
            color: "inherit",
            textDecoration: "none",
          }}
        >
          Send another document
        </a>
      </p>
    </main>
  );
}
