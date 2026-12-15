"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import HomeHeader from "../../components/HomeHeader";
import SigningLinkPanel from "../../components/SigningLinkPanel";
import UpgradeAction from "../../components/UpgradeAction";
import {
  ApiError,
  deleteDocument,
  getAuthToken,
  logout,
  mediaUrl,
  myAccount,
  myDashboard,
  startCheckout,
  type AccountInfo,
  type DashboardData,
  type DocumentInfo,
} from "../../lib/api";

const page: React.CSSProperties = {
  maxWidth: "52rem",
  margin: "0 auto",
  padding: "2rem 1rem",
  display: "flex",
  flexDirection: "column",
  gap: "1.5rem",
};

const card: React.CSSProperties = {
  border: "1px solid #e5e7eb",
  borderRadius: "0.5rem",
  padding: "1.25rem",
};

const button: React.CSSProperties = {
  padding: "0.6rem 1rem",
  fontSize: "0.95rem",
  border: "none",
  borderRadius: "0.375rem",
  background: "#2563eb",
  color: "#fff",
  cursor: "pointer",
};

const ghost: React.CSSProperties = {
  ...button,
  background: "#f3f4f6",
  color: "#111",
};

type DocTab = "in-progress" | "draft" | "complete" | "expired";

const TABS: { id: DocTab; label: string }[] = [
  { id: "in-progress", label: "In Progress" },
  { id: "draft", label: "Draft" },
  { id: "complete", label: "Complete" },
  { id: "expired", label: "Expired" },
];

function tabDocuments(documents: DocumentInfo[], tab: DocTab): DocumentInfo[] {
  if (tab === "draft") return documents.filter((d) => d.status === "draft");
  if (tab === "complete") return documents.filter((d) => d.status === "signed");
  if (tab === "expired") return documents.filter((d) => d.status === "expired");
  return documents.filter((d) => d.status === "pending");
}

/** The file a dashboard row downloads: the signed copy once the
 * document is signed, the original upload otherwise. */
function downloadFile(d: DocumentInfo): { url: string; name: string } | null {
  if (d.status === "signed" && d.signed_file) {
    const url = mediaUrl(d.signed_file);
    return url ? { url, name: `${d.title} (signed).pdf` } : null;
  }
  const url = mediaUrl(d.original_file);
  return url ? { url, name: d.original_filename || `${d.title}.pdf` } : null;
}

export default function DashboardPage() {
  const router = useRouter();
  const [account, setAccount] = useState<AccountInfo | null>(null);
  const [dash, setDash] = useState<DashboardData | null>(null);
  const [error, setError] = useState("");
  const [billingMsg, setBillingMsg] = useState("");
  const [activeTab, setActiveTab] = useState<DocTab>("in-progress");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  useEffect(() => {
    if (!getAuthToken()) {
      router.replace("/login");
      return;
    }
    (async () => {
      try {
        // The loads are independent reads, so fetch them in
        // parallel instead of one after another: the page renders
        // nothing until account and dashboard resolve, so the
        // sequential version paid a full round trip per call.
        // Account settings (branding, API keys, webhooks) live on
        // the account page and are not fetched here.
        const [acct, d] = await Promise.all([myAccount(), myDashboard()]);
        setAccount(acct);
        setDash(d);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          router.replace("/login");
        } else {
          setError(err instanceof Error ? err.message : "Failed to load");
        }
      }
    })();
  }, [router]);

  const upgrade = async (
    plan: "monthly" | "annual" = "monthly",
    autoRenewalAcknowledged = false,
  ) => {
    setBillingMsg("");
    try {
      window.location.href = await startCheckout(
        plan,
        autoRenewalAcknowledged,
      );
    } catch (err) {
      setBillingMsg(err instanceof Error ? err.message : "Checkout failed");
    }
  };

  // Delete a document at any status (drafts included): removes the
  // document, its sessions, and its files.
  const removeDocument = async (docId: string) => {
    setDeletingId(docId);
    try {
      await deleteDocument(docId);
      setDash((prev) =>
        prev
          ? { ...prev, documents: prev.documents.filter((d) => d.id !== docId) }
          : prev
      );
      setConfirmDeleteId(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete document");
    } finally {
      setDeletingId(null);
    }
  };

  if (error) {
    return <main style={page}><p style={{ color: "#b91c1c" }}>{error}</p></main>;
  }
  if (!account || !dash) {
    return <main style={page}><p>Loading…</p></main>;
  }

  // Free tier: 1 document pending signature at a time. The limit is
  // enforced at send time (a 409 from the send endpoint), so drafts
  // are always allowed - drafts never count toward it - and starting
  // a draft from here is never blocked.
  const pendingDoc = dash.documents.find((d) => d.status === "pending");
  const atPendingLimit = !dash.is_premium && pendingDoc !== undefined;
  const visibleDocs = tabDocuments(dash.documents, activeTab);

  return (
    <main style={page}>
      <HomeHeader />
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem" }}>
        <h1 style={{ margin: 0 }}>Your documents</h1>
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
          <a href="/send" style={{ ...button, textDecoration: "none" }}>
            Send a Document
          </a>
          <a href="/verify" style={{ ...ghost, textDecoration: "none" }}>
            Verify a Document
          </a>
          <a href="/account" style={{ ...ghost, textDecoration: "none" }}>
            Account
          </a>
          <button
            onClick={() => logout().then(() => router.push("/"))}
            style={ghost}
          >
            Log Out
          </button>
        </div>
      </div>

      {atPendingLimit && (
        <p style={{ margin: 0, opacity: 0.75, fontSize: "0.9rem" }}>
          The free plan allows 1 document pending signature at a time - one
          document is still pending. You can still start a draft (drafts
          don&apos;t count toward the limit); the limit applies when you
          send, once the pending document has been signed or expires, or{" "}
          <UpgradeAction
            loggedIn
            onUpgrade={(ack) => upgrade("annual", ack)}
          >
            upgrade to premium
          </UpgradeAction>{" "}
          to send more now.
        </p>
      )}
      {billingMsg && (
        <p style={{ color: "#b91c1c", margin: 0 }}>{billingMsg}</p>
      )}
      {!account.email_verified && (
        <p style={{ margin: 0, opacity: 0.75 }}>
          Verify your email to see documents you have signed here -
          check your inbox for the verification link.
        </p>
      )}

      {dash.documents.length === 0 ? (
        <p style={{ opacity: 0.6 }}>
          No documents yet. <a href="/send">Send your first document</a>.
        </p>
      ) : (
        <>
          <h2 style={{ margin: "0.5rem 0 0", fontSize: "1.25rem" }}>
            Documents you&apos;ve sent
          </h2>
          <div
            role="tablist"
            aria-label="Documents"
            style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}
          >
            {TABS.map((t) => {
              const active = activeTab === t.id;
              return (
                <button
                  key={t.id}
                  role="tab"
                  aria-selected={active}
                  onClick={() => setActiveTab(t.id)}
                  style={active ? button : ghost}
                >
                  {t.label} ({tabDocuments(dash.documents, t.id).length})
                </button>
              );
            })}
          </div>
          {visibleDocs.length === 0 ? (
            <p style={{ opacity: 0.6 }}>
              {activeTab === "in-progress"
                ? "No documents in progress."
                : activeTab === "draft"
                  ? "No drafts."
                  : activeTab === "expired"
                    ? "No expired documents."
                    : "No completed documents."}
            </p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
              {visibleDocs.map((d) => {
                const file = downloadFile(d);
                return (
                  <div key={d.id} data-testid={`doc-row-${d.id}`} style={card}>
                    <a
                      href={d.status === "draft" ? `/send?draft=${d.id}&step=1` : `/d/${d.id}`}
                      style={{ textDecoration: "none", color: "inherit", display: "block" }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", gap: "1rem", flexWrap: "wrap" }}>
                        <div style={{ fontWeight: 600 }}>{d.title}</div>
                        <div
                          style={{
                            fontSize: "0.8rem",
                            padding: "0.2rem 0.6rem",
                            borderRadius: "999px",
                            background:
                              d.status === "signed"
                                ? "#dcfce7"
                                : d.status === "draft"
                                  ? "#dbeafe"
                                  : "#fef3c7",
                            whiteSpace: "nowrap",
                            height: "fit-content",
                          }}
                        >
                          {d.status === "draft" ? "draft" : d.status}
                        </div>
                      </div>
                      <div style={{ fontSize: "0.85rem", opacity: 0.6, marginTop: "0.25rem" }}>
                        {new Date(d.created_at).toLocaleString()} · {d.sender_email}
                      </div>
                    </a>
                    <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.75rem", flexWrap: "wrap", alignItems: "center" }}>
                      {d.status === "draft" && (
                        <a
                          href={`/send?draft=${d.id}&step=1`}
                          style={{ ...ghost, textDecoration: "none" }}
                        >
                          Continue draft
                        </a>
                      )}
                      {file && (
                        <a
                          href={file.url}
                          download={file.name}
                          style={{ ...ghost, textDecoration: "none" }}
                        >
                          Download
                        </a>
                      )}
                      {confirmDeleteId === d.id ? (
                        <>
                          <span style={{ fontSize: "0.9rem" }}>
                            Delete this document? The document and its files
                            will be removed.
                          </span>
                          <button
                            onClick={() => removeDocument(d.id)}
                            disabled={deletingId === d.id}
                            style={ghost}
                          >
                            {deletingId === d.id ? "Deleting…" : "Confirm delete"}
                          </button>
                          <button
                            onClick={() => setConfirmDeleteId(null)}
                            disabled={deletingId === d.id}
                            style={ghost}
                          >
                            Cancel
                          </button>
                        </>
                      ) : (
                        <button onClick={() => setConfirmDeleteId(d.id)} style={ghost}>
                          Delete
                        </button>
                      )}
                    </div>
                    {d.status === "pending" && d.signing_url && (
                      <SigningLinkPanel signingUrl={d.signing_url} />
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}

      {dash.signed_documents.length > 0 && (
        <>
          <h2 style={{ margin: "0.5rem 0 0", fontSize: "1.25rem" }}>
            Documents you&apos;ve signed
          </h2>
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
            {dash.signed_documents.map((d) => (
              <a
                key={d.id}
                href={`/d/${d.id}`}
                style={{ ...card, textDecoration: "none", color: "inherit" }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", gap: "1rem", flexWrap: "wrap" }}>
                  <div style={{ fontWeight: 600 }}>{d.title}</div>
                  <div
                    style={{
                      fontSize: "0.8rem",
                      padding: "0.2rem 0.6rem",
                      borderRadius: "999px",
                      background: "#dcfce7",
                      whiteSpace: "nowrap",
                      height: "fit-content",
                    }}
                  >
                    signed
                  </div>
                </div>
                <div style={{ fontSize: "0.85rem", opacity: 0.6, marginTop: "0.25rem" }}>
                  {new Date(d.created_at).toLocaleString()} · sent by {d.sender_email}
                </div>
              </a>
            ))}
          </div>
        </>
      )}
    </main>
  );
}
