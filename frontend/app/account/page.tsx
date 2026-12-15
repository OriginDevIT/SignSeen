"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import HomeHeader from "../../components/HomeHeader";
import FileInput from "../../components/FileInput";
import UpgradeAction from "../../components/UpgradeAction";
import AutoRenewalAcknowledgment from "../../components/AutoRenewalAcknowledgment";
import {
  ApiError,
  WEBHOOK_EVENT_TYPES,
  createApiKey,
  createWebhook,
  deleteWebhook,
  getAuthToken,
  getBranding,
  listApiKeys,
  listWebhookDeliveries,
  listWebhooks,
  mediaUrl,
  myAccount,
  myDashboard,
  openBillingPortal,
  revokeApiKey,
  rotateApiKey,
  rotateWebhookSecret,
  setAlertsEnabled,
  pauseBilling,
  resumeBilling,
  startCheckout,
  updateBranding,
  updateWebhook,
  type AccountInfo,
  type ApiKeyCreated,
  type ApiKeyInfo,
  type BrandingInfo,
  type DashboardData,
  type WebhookDeliveryInfo,
  type WebhookEndpointCreated,
  type WebhookEndpointInfo,
  type WebhookEventType,
} from "../../lib/api";

function mb(bytes: number): string {
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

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

export default function AccountPage() {
  const router = useRouter();
  const [account, setAccount] = useState<AccountInfo | null>(null);
  const [dash, setDash] = useState<DashboardData | null>(null);
  const [error, setError] = useState("");
  const [billingMsg, setBillingMsg] = useState("");
  const [busyBilling, setBusyBilling] = useState(false);
  // Auto-renewal acknowledgment (#432) for the plan buttons below:
  // unchecked by default. Inline upgrade links collect their own
  // acknowledgment in the UpgradeAction dialog.
  const [renewalAcknowledged, setRenewalAcknowledged] = useState(false);
  const [branding, setBranding] = useState<BrandingInfo | null>(null);
  const [brandName, setBrandName] = useState("");
  const [brandColor, setBrandColor] = useState("");
  const [brandLogoFile, setBrandLogoFile] = useState<File | null>(null);
  const [brandingMsg, setBrandingMsg] = useState("");
  const [busyBranding, setBusyBranding] = useState(false);
  const [logoInputKey, setLogoInputKey] = useState(0);
  const [alertsMsg, setAlertsMsg] = useState("");
  const [busyAlerts, setBusyAlerts] = useState(false);
  const [apiKeys, setApiKeys] = useState<ApiKeyInfo[]>([]);
  const [newKeyName, setNewKeyName] = useState("");
  // The full key, shown once after creation or rotation - the server
  // never returns it again.
  const [createdKey, setCreatedKey] = useState<ApiKeyCreated | null>(null);
  const [apiKeysMsg, setApiKeysMsg] = useState("");
  const [busyApiKeys, setBusyApiKeys] = useState(false);
  const [confirmRevokeId, setConfirmRevokeId] = useState<string | null>(null);
  const [busyKeyId, setBusyKeyId] = useState<string | null>(null);
  // Webhooks (#261): endpoints that receive signed document events.
  const [webhooks, setWebhooks] = useState<WebhookEndpointInfo[]>([]);
  const [newWebhookUrl, setNewWebhookUrl] = useState("");
  const [newWebhookEvents, setNewWebhookEvents] = useState<WebhookEventType[]>(
    [...WEBHOOK_EVENT_TYPES]
  );
  // The full signing secret, shown once after creation or rotation.
  const [createdWebhook, setCreatedWebhook] =
    useState<WebhookEndpointCreated | null>(null);
  const [webhooksMsg, setWebhooksMsg] = useState("");
  const [busyWebhooks, setBusyWebhooks] = useState(false);
  const [confirmDeleteEndpointId, setConfirmDeleteEndpointId] = useState<
    string | null
  >(null);
  const [busyEndpointId, setBusyEndpointId] = useState<string | null>(null);
  const [deliveriesEndpointId, setDeliveriesEndpointId] = useState<
    string | null
  >(null);
  const [deliveries, setDeliveries] = useState<WebhookDeliveryInfo[]>([]);
  const [deliveriesMsg, setDeliveriesMsg] = useState("");
  const [busyDeliveries, setBusyDeliveries] = useState(false);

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
        const [acct, d, b, keys, hooks] = await Promise.all([
          myAccount(),
          myDashboard(),
          // Branding is a settings extra; a failure here shouldn't
          // take down the whole account page.
          getBranding().catch(() => null),
          // API keys likewise: a failure loads an empty list.
          listApiKeys().catch(() => []),
          // Webhooks likewise: a failure loads an empty list.
          listWebhooks().catch(() => []),
        ]);
        setAccount(acct);
        setDash(d);
        if (b) {
          setBranding(b);
          setBrandName(b.brand_name);
          setBrandColor(b.brand_color);
        }
        setApiKeys(keys);
        setWebhooks(hooks);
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
    autoRenewalAcknowledged = renewalAcknowledged,
  ) => {
    setBillingMsg("");
    setBusyBilling(true);
    try {
      window.location.href = await startCheckout(
        plan,
        autoRenewalAcknowledged,
      );
    } catch (err) {
      setBillingMsg(err instanceof Error ? err.message : "Checkout failed");
      setBusyBilling(false);
    }
  };


  const toggleAlerts = async (enabled: boolean) => {
    setAlertsMsg("");
    setBusyAlerts(true);
    try {
      setAccount(await setAlertsEnabled(enabled));
    } catch (err) {
      setAlertsMsg(err instanceof Error ? err.message : "Could not save");
    } finally {
      setBusyAlerts(false);
    }
  };

  const portal = async () => {
    setBillingMsg("");
    setBusyBilling(true);
    try {
      window.location.href = await openBillingPortal();
    } catch (err) {
      setBillingMsg(err instanceof Error ? err.message : "Portal failed");
      setBusyBilling(false);
    }
  };

  const togglePause = async () => {
    setBillingMsg("");
    setBusyBilling(true);
    try {
      if (account?.billing_status === "paused") {
        await resumeBilling();
      } else {
        await pauseBilling();
      }
      setAccount(await myAccount());
    } catch (err) {
      setBillingMsg(err instanceof Error ? err.message : "Billing change failed");
    } finally {
      setBusyBilling(false);
    }
  };

  const saveBranding = async () => {
    setBrandingMsg("");
    setBusyBranding(true);
    try {
      const b = await updateBranding({
        brandName: brandName.trim(),
        brandColor: brandColor.trim(),
        logoFile: brandLogoFile,
      });
      setBranding(b);
      setBrandName(b.brand_name);
      setBrandColor(b.brand_color);
      setBrandLogoFile(null);
      setLogoInputKey((k) => k + 1);
      setBrandingMsg("Branding saved.");
    } catch (err) {
      setBrandingMsg(err instanceof Error ? err.message : "Could not save branding");
    } finally {
      setBusyBranding(false);
    }
  };

  // API keys (#260): the raw key is shown once, at creation or
  // rotation - the list below carries the prefix only.
  const createKey = async (e: React.FormEvent) => {
    e.preventDefault();
    setApiKeysMsg("");
    setCreatedKey(null);
    setBusyApiKeys(true);
    try {
      const created = await createApiKey(newKeyName.trim());
      setApiKeys((prev) => [created, ...prev]);
      setCreatedKey(created);
      setNewKeyName("");
    } catch (err) {
      setApiKeysMsg(err instanceof Error ? err.message : "Could not create key");
    } finally {
      setBusyApiKeys(false);
    }
  };

  const revokeKey = async (keyId: string) => {
    setApiKeysMsg("");
    setBusyKeyId(keyId);
    try {
      const revoked = await revokeApiKey(keyId);
      setApiKeys((prev) =>
        prev.map((k) => (k.id === keyId ? revoked : k))
      );
      setConfirmRevokeId(null);
    } catch (err) {
      setApiKeysMsg(err instanceof Error ? err.message : "Could not revoke key");
    } finally {
      setBusyKeyId(null);
    }
  };

  const rotateKey = async (keyId: string) => {
    setApiKeysMsg("");
    setCreatedKey(null);
    setBusyKeyId(keyId);
    try {
      const created = await rotateApiKey(keyId);
      setCreatedKey(created);
      // The old key is revoked server-side: reload the list so it
      // shows revoked instead of staying active here.
      setApiKeys(await listApiKeys());
    } catch (err) {
      setApiKeysMsg(err instanceof Error ? err.message : "Could not rotate key");
    } finally {
      setBusyKeyId(null);
    }
  };

  // Webhooks (#261): the raw signing secret is shown once, at
  // creation or rotation - the list below carries the prefix only.
  const toggleNewWebhookEvent = (event: WebhookEventType) => {
    setNewWebhookEvents((prev) =>
      prev.includes(event)
        ? prev.filter((e) => e !== event)
        : [...prev, event]
    );
  };

  const createWebhookEndpoint = async (e: React.FormEvent) => {
    e.preventDefault();
    setWebhooksMsg("");
    setCreatedWebhook(null);
    setBusyWebhooks(true);
    try {
      const created = await createWebhook(
        newWebhookUrl.trim(),
        newWebhookEvents
      );
      setWebhooks((prev) => [created, ...prev]);
      setCreatedWebhook(created);
      setNewWebhookUrl("");
      setNewWebhookEvents([...WEBHOOK_EVENT_TYPES]);
    } catch (err) {
      setWebhooksMsg(
        err instanceof Error ? err.message : "Could not create endpoint"
      );
    } finally {
      setBusyWebhooks(false);
    }
  };

  const deleteWebhookEndpoint = async (endpointId: string) => {
    setWebhooksMsg("");
    setBusyEndpointId(endpointId);
    try {
      await deleteWebhook(endpointId);
      setWebhooks((prev) => prev.filter((w) => w.id !== endpointId));
      setConfirmDeleteEndpointId(null);
      if (deliveriesEndpointId === endpointId) {
        setDeliveriesEndpointId(null);
        setDeliveries([]);
      }
    } catch (err) {
      setWebhooksMsg(
        err instanceof Error ? err.message : "Could not delete endpoint"
      );
    } finally {
      setBusyEndpointId(null);
    }
  };

  const rotateWebhook = async (endpointId: string) => {
    setWebhooksMsg("");
    setCreatedWebhook(null);
    setBusyEndpointId(endpointId);
    try {
      const created = await rotateWebhookSecret(endpointId);
      setCreatedWebhook(created);
      setWebhooks(await listWebhooks());
    } catch (err) {
      setWebhooksMsg(
        err instanceof Error ? err.message : "Could not rotate secret"
      );
    } finally {
      setBusyEndpointId(null);
    }
  };

  const toggleWebhookEndpoint = async (
    endpoint: WebhookEndpointInfo
  ) => {
    setWebhooksMsg("");
    setBusyEndpointId(endpoint.id);
    try {
      const updated = await updateWebhook(endpoint.id, {
        is_active: !endpoint.is_active,
      });
      setWebhooks((prev) =>
        prev.map((w) => (w.id === endpoint.id ? updated : w))
      );
    } catch (err) {
      setWebhooksMsg(
        err instanceof Error
          ? err.message
          : "Could not update endpoint"
      );
    } finally {
      setBusyEndpointId(null);
    }
  };

  const showDeliveries = async (endpointId: string) => {
    if (deliveriesEndpointId === endpointId) {
      setDeliveriesEndpointId(null);
      setDeliveries([]);
      return;
    }
    setDeliveriesMsg("");
    setBusyDeliveries(true);
    try {
      const log = await listWebhookDeliveries(endpointId);
      setDeliveries(log.deliveries);
      setDeliveriesEndpointId(endpointId);
    } catch (err) {
      setDeliveriesMsg(
        err instanceof Error ? err.message : "Could not load deliveries"
      );
    } finally {
      setBusyDeliveries(false);
    }
  };

  if (error) {
    return <main style={page}><p style={{ color: "#b91c1c" }}>{error}</p></main>;
  }
  if (!account || !dash) {
    return <main style={page}><p>Loading…</p></main>;
  }

  const pct = Math.min(
    100,
    (dash.storage_used_bytes / dash.storage_limit_bytes) * 100
  );

  return (
    <main style={page}>
      <HomeHeader />
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem" }}>
        <h1 style={{ margin: 0 }}>Account</h1>
        <a href="/dashboard" style={{ ...ghost, textDecoration: "none" }}>
          Back to Dashboard
        </a>
      </div>

      <div style={card}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.75rem" }}>
          <div>
            <div style={{ fontWeight: 600 }}>
              {account.name ? `${account.name} - ` : ""}
              {account.email}
            </div>
            <div style={{ opacity: 0.6, fontSize: "0.9rem" }}>
              {account.tier === "premium"
                ? dash.is_premium
                  ? "Premium plan"
                  : account.billing_status === "paused"
                    ? "Premium plan (paused)"
                    : "Premium plan (suspended)"
                : "Free plan"}
            </div>
            <div style={{ fontSize: "0.9rem", marginTop: "0.25rem" }}>
              <a href="/profile">Profile</a>
            </div>
          </div>
          {account.billing_status === "suspended" ? (
            <button onClick={portal} disabled={busyBilling} style={ghost}>
              Manage billing
            </button>
          ) : dash.is_premium ? (
            <>
              <button onClick={portal} disabled={busyBilling} style={ghost}>
                Manage billing
              </button>
              <button onClick={togglePause} disabled={busyBilling} style={ghost}>
                {busyBilling
                  ? "…"
                  : account.billing_status === "paused"
                    ? "Resume subscription"
                    : "Pause subscription"}
              </button>
            </>
          ) : (
            <>
              <button
                onClick={() => upgrade("annual")}
                disabled={busyBilling || !renewalAcknowledged}
                style={{
                  ...button,
                  opacity: busyBilling || !renewalAcknowledged ? 0.45 : 1,
                  cursor:
                    busyBilling || !renewalAcknowledged
                      ? "not-allowed"
                      : "pointer",
                }}
              >
                {busyBilling ? "…" : "Premium - $50/yr - Save $10/yr"}
              </button>
              <button
                onClick={() => upgrade("monthly")}
                disabled={busyBilling || !renewalAcknowledged}
                style={{
                  ...ghost,
                  opacity: busyBilling || !renewalAcknowledged ? 0.45 : 1,
                  cursor:
                    busyBilling || !renewalAcknowledged
                      ? "not-allowed"
                      : "pointer",
                }}
              >
                {busyBilling ? "…" : "Premium - $5/mo"}
              </button>
            </>
          )}
        </div>
        {!dash.is_premium && account.billing_status !== "suspended" && (
          <div style={{ marginTop: "0.75rem" }}>
            <AutoRenewalAcknowledgment
              plan="both"
              checked={renewalAcknowledged}
              onChange={setRenewalAcknowledged}
            />
          </div>
        )}
        {dash.is_premium && (
          <p style={{ margin: "0.75rem 0 0", opacity: 0.75 }}>
            Your Premium subscription renews automatically until you
            cancel. You can cancel online at any time: Manage billing
            opens the billing portal, where cancelling stops future
            renewals and Premium continues until the end of the
            current paid period. Except where required by law,
            payments are non-refundable.
          </p>
        )}
        {account.billing_status === "suspended" && (
          <p style={{ color: "#b91c1c", margin: "0.75rem 0 0" }}>
            Premium is suspended - a payment failed. Update your payment
            method to restore premium features. Accounts suspended for
            180 days expire, and stored documents are removed 180 days
            after expiry.
          </p>
        )}
        {account.billing_status === "paused" && (
          <p style={{ margin: "0.75rem 0 0", opacity: 0.75 }}>
            Your subscription is paused - premium features are off, and
            your documents are kept. Resume any time.
          </p>
        )}
        {!account.email_verified && (
          <p style={{ margin: "0.75rem 0 0", opacity: 0.75 }}>
            Verify your email to see documents you have signed here -
            check your inbox for the verification link.
          </p>
        )}
        {billingMsg && (
          <p style={{ color: "#b91c1c", margin: "0.75rem 0 0" }}>{billingMsg}</p>
        )}
        <div style={{ marginTop: "1rem" }}>
          <div style={{ fontSize: "0.85rem", opacity: 0.7 }}>
            Storage: {mb(dash.storage_used_bytes)} of {mb(dash.storage_limit_bytes)}
          </div>
          <div
            style={{
              height: "0.5rem",
              background: "#e5e7eb",
              borderRadius: "0.25rem",
              marginTop: "0.25rem",
            }}
          >
            <div
              style={{
                width: `${pct}%`,
                height: "100%",
                background: "#2563eb",
                borderRadius: "0.25rem",
              }}
            />
          </div>
        </div>
        <div style={{ marginTop: "1rem" }}>
          <label
            style={{
              display: "flex",
              gap: "0.5rem",
              alignItems: "flex-start",
              fontSize: "0.9rem",
              cursor: "pointer",
            }}
          >
            <input
              type="checkbox"
              checked={account.alerts_enabled}
              disabled={!dash.is_premium || busyAlerts}
              onChange={(e) => toggleAlerts(e.target.checked)}
              style={{ marginTop: "0.2rem" }}
            />
            <span>
              <span style={{ fontWeight: 600 }}>Signing alerts</span>
              <br />
              <span style={{ opacity: 0.65 }}>
                Email when a signer views a document or a signing link is
                about to expire. Premium accounts only.
              </span>
            </span>
          </label>
          {alertsMsg && (
            <p style={{ color: "#b91c1c", margin: "0.5rem 0 0" }}>{alertsMsg}</p>
          )}
        </div>
      </div>

      <div style={card}>
        <h2 style={{ margin: "0 0 0.25rem", fontSize: "1.15rem" }}>Branding</h2>
        <p style={{ opacity: 0.65, margin: "0 0 1rem", fontSize: "0.9rem" }}>
          Your brand on the signing page, the sealed-PDF certificate, and
          signed-copy emails for documents you send.
          {!dash.is_premium && (
            <>
              {" Premium feature - "}
              <UpgradeAction
                loggedIn
                onUpgrade={(ack) => upgrade("annual", ack)}
              >
                upgrade
              </UpgradeAction>
              {" to enable it."}
            </>
          )}
        </p>
        <div style={{ display: "grid", gap: "0.9rem", maxWidth: "26rem" }}>
          <label style={{ display: "grid", gap: "0.35rem", fontSize: "0.9rem" }}>
            Brand name
            <input
              type="text"
              value={brandName}
              disabled={!dash.is_premium || busyBranding}
              onChange={(e) => setBrandName(e.target.value)}
              placeholder="e.g. Acme Legal"
              style={{ padding: "0.6rem 0.7rem", border: "1px solid #d1d5db", borderRadius: 8, fontSize: "1rem" }}
            />
          </label>
          <label style={{ display: "grid", gap: "0.35rem", fontSize: "0.9rem" }}>
            Accent color
            <span style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
              <input
                type="color"
                value={brandColor || "#2563eb"}
                disabled={!dash.is_premium || busyBranding}
                onChange={(e) => setBrandColor(e.target.value)}
                style={{ width: "3rem", height: "2.4rem", padding: 0, border: "1px solid #d1d5db", borderRadius: 8, background: "#fff" }}
              />
              <input
                type="text"
                value={brandColor}
                disabled={!dash.is_premium || busyBranding}
                onChange={(e) => setBrandColor(e.target.value)}
                placeholder="#2563eb"
                style={{ flex: 1, padding: "0.6rem 0.7rem", border: "1px solid #d1d5db", borderRadius: 8, fontSize: "1rem" }}
              />
            </span>
          </label>
          <label
            htmlFor="brand-logo-input"
            style={{ display: "grid", gap: "0.35rem", fontSize: "0.9rem" }}
          >
            Logo
            {branding?.brand_logo && (
              <img
                src={mediaUrl(branding.brand_logo) ?? ""}
                alt="Current brand logo"
                style={{ maxHeight: 56, maxWidth: 180, objectFit: "contain", alignSelf: "start" }}
              />
            )}
          </label>
          <FileInput
            key={logoInputKey}
            id="brand-logo-input"
            accept="image/*"
            disabled={!dash.is_premium || busyBranding}
            buttonLabel="Choose logo"
            buttonStyle={button}
            fileName={brandLogoFile?.name ?? null}
            onChange={(f) => setBrandLogoFile(f)}
          />
          <div>
            <button onClick={saveBranding} disabled={!dash.is_premium || busyBranding} style={{ ...button, opacity: dash.is_premium ? 1 : 0.5, cursor: dash.is_premium ? "pointer" : "not-allowed" }}>
              {busyBranding ? "Saving…" : "Save branding"}
            </button>
          </div>
          {brandingMsg && (
            <p style={{ margin: 0, fontSize: "0.9rem", color: brandingMsg === "Branding saved." ? "#15803d" : "#b91c1c" }}>
              {brandingMsg}
            </p>
          )}
        </div>
      </div>

      <div style={card}>
        <h2 style={{ margin: "0 0 0.25rem", fontSize: "1.15rem" }}>API keys</h2>
        <p style={{ opacity: 0.65, margin: "0 0 1rem", fontSize: "0.9rem" }}>
          Keys for the versioned public API (/api/v1/) - see the
          OpenAPI documentation in the repository (docs/openapi.yaml).
          A key acts as your account, so keep it secret. The full key
          is shown once, when created or rotated.
        </p>
        {createdKey && (
          <div
            style={{
              border: "1px solid #fbbf24",
              background: "#fffbeb",
              borderRadius: "0.5rem",
              padding: "0.75rem",
              marginBottom: "1rem",
            }}
          >
            <div style={{ fontWeight: 600, fontSize: "0.9rem" }}>
              Copy this key now - it cannot be shown again.
            </div>
            <code
              style={{
                display: "block",
                wordBreak: "break-all",
                marginTop: "0.5rem",
                fontSize: "0.9rem",
              }}
            >
              {createdKey.key}
            </code>
            <button
              onClick={() => setCreatedKey(null)}
              style={{ ...ghost, marginTop: "0.75rem" }}
            >
              Done
            </button>
          </div>
        )}
        <form
          onSubmit={createKey}
          style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}
        >
          <input
            type="text"
            value={newKeyName}
            onChange={(e) => setNewKeyName(e.target.value)}
            placeholder="Key name, e.g. CI runner"
            aria-label="New API key name"
            style={{ flex: 1, minWidth: "12rem", padding: "0.6rem 0.7rem", border: "1px solid #d1d5db", borderRadius: 8, fontSize: "1rem" }}
          />
          <button type="submit" disabled={busyApiKeys || !newKeyName.trim()} style={button}>
            {busyApiKeys ? "Creating…" : "Create key"}
          </button>
        </form>
        {apiKeysMsg && (
          <p style={{ color: "#b91c1c", margin: "0.75rem 0 0", fontSize: "0.9rem" }}>{apiKeysMsg}</p>
        )}
        {apiKeys.length === 0 ? (
          <p style={{ opacity: 0.6, margin: "1rem 0 0", fontSize: "0.9rem" }}>
            No API keys yet.
          </p>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem", marginTop: "1rem" }}>
            {apiKeys.map((k) => (
              <div
                key={k.id}
                data-testid={`api-key-row-${k.id}`}
                style={{ border: "1px solid #e5e7eb", borderRadius: "0.5rem", padding: "0.75rem" }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", gap: "1rem", flexWrap: "wrap" }}>
                  <div style={{ fontWeight: 600 }}>{k.name}</div>
                  <div style={{ fontSize: "0.85rem", opacity: 0.6 }}>
                    {k.revoked_at ? "revoked" : "active"}
                  </div>
                </div>
                <div style={{ fontSize: "0.85rem", opacity: 0.6, marginTop: "0.25rem" }}>
                  {k.key_prefix}… · created {new Date(k.created_at).toLocaleString()}
                  {k.last_used_at
                    ? ` · last used ${new Date(k.last_used_at).toLocaleString()}`
                    : " · never used"}
                </div>
                {!k.revoked_at && (
                  <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.75rem", flexWrap: "wrap", alignItems: "center" }}>
                    <button
                      onClick={() => rotateKey(k.id)}
                      disabled={busyKeyId === k.id}
                      style={ghost}
                    >
                      {busyKeyId === k.id ? "…" : "Rotate"}
                    </button>
                    {confirmRevokeId === k.id ? (
                      <>
                        <span style={{ fontSize: "0.9rem" }}>
                          Revoke this key? It stops working immediately.
                        </span>
                        <button
                          onClick={() => revokeKey(k.id)}
                          disabled={busyKeyId === k.id}
                          style={ghost}
                        >
                          {busyKeyId === k.id ? "Revoking…" : "Confirm revoke"}
                        </button>
                        <button
                          onClick={() => setConfirmRevokeId(null)}
                          disabled={busyKeyId === k.id}
                          style={ghost}
                        >
                          Cancel
                        </button>
                      </>
                    ) : (
                      <button onClick={() => setConfirmRevokeId(k.id)} style={ghost}>
                        Revoke
                      </button>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      <div style={card}>
        <h2 style={{ margin: "0 0 0.25rem", fontSize: "1.15rem" }}>Webhooks</h2>
        <p style={{ opacity: 0.65, margin: "0 0 1rem", fontSize: "0.9rem" }}>
          Signed notifications for document events (sent, viewed, signed,
          completed, declined, expired) - see docs/webhooks.md in the
          repository. Every delivery carries an HMAC signature header
          over the payload plus a timestamp, so your receiver can
          verify it and reject replays. The full signing secret is
          shown once, when created or rotated.
        </p>
        {createdWebhook && (
          <div
            style={{
              border: "1px solid #fbbf24",
              background: "#fffbeb",
              borderRadius: "0.5rem",
              padding: "0.75rem",
              marginBottom: "1rem",
            }}
          >
            <div style={{ fontWeight: 600, fontSize: "0.9rem" }}>
              Copy this signing secret now - it cannot be shown again.
            </div>
            <code
              style={{
                display: "block",
                wordBreak: "break-all",
                marginTop: "0.5rem",
                fontSize: "0.9rem",
              }}
            >
              {createdWebhook.secret}
            </code>
            <button
              onClick={() => setCreatedWebhook(null)}
              style={{ ...ghost, marginTop: "0.75rem" }}
            >
              Done
            </button>
          </div>
        )}
        <form
          onSubmit={createWebhookEndpoint}
          style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}
        >
          <input
            type="url"
            value={newWebhookUrl}
            onChange={(e) => setNewWebhookUrl(e.target.value)}
            placeholder="Endpoint URL, e.g. https://example.com/hooks/signseen"
            aria-label="New webhook endpoint URL"
            style={{ flex: 1, padding: "0.6rem 0.7rem", border: "1px solid #d1d5db", borderRadius: 8, fontSize: "1rem" }}
          />
          <div
            style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap" }}
            role="group"
            aria-label="Subscribed events"
          >
            {WEBHOOK_EVENT_TYPES.map((event) => (
              <label
                key={event}
                style={{ fontSize: "0.9rem", display: "flex", gap: "0.35rem", alignItems: "center" }}
              >
                <input
                  type="checkbox"
                  checked={newWebhookEvents.includes(event)}
                  onChange={() => toggleNewWebhookEvent(event)}
                />
                {event}
              </label>
            ))}
          </div>
          <div>
            <button
              type="submit"
              disabled={
                busyWebhooks ||
                !newWebhookUrl.trim() ||
                newWebhookEvents.length === 0
              }
              style={button}
            >
              {busyWebhooks ? "Creating…" : "Create endpoint"}
            </button>
          </div>
        </form>
        {webhooksMsg && (
          <p style={{ color: "#b91c1c", margin: "0.75rem 0 0", fontSize: "0.9rem" }}>{webhooksMsg}</p>
        )}
        {webhooks.length === 0 ? (
          <p style={{ opacity: 0.6, margin: "1rem 0 0", fontSize: "0.9rem" }}>
            No webhook endpoints yet.
          </p>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem", marginTop: "1rem" }}>
            {webhooks.map((w) => (
              <div
                key={w.id}
                data-testid={`webhook-row-${w.id}`}
                style={{ border: "1px solid #e5e7eb", borderRadius: "0.5rem", padding: "0.75rem" }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", gap: "1rem", flexWrap: "wrap" }}>
                  <div style={{ fontWeight: 600, wordBreak: "break-all" }}>{w.url}</div>
                  <div style={{ fontSize: "0.85rem", opacity: 0.6 }}>
                    {w.is_active ? "active" : "disabled"}
                  </div>
                </div>
                <div style={{ fontSize: "0.85rem", opacity: 0.6, marginTop: "0.25rem" }}>
                  {w.secret_prefix}… · {w.events.join(", ")}
                  {w.consecutive_failures > 0 &&
                    ` · ${w.consecutive_failures} failed ${w.consecutive_failures === 1 ? "attempt" : "attempts"} in a row`}
                  {w.disabled_at &&
                    ` · disabled ${new Date(w.disabled_at).toLocaleString()}`}
                </div>
                <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.75rem", flexWrap: "wrap", alignItems: "center" }}>
                  <button
                    onClick={() => rotateWebhook(w.id)}
                    disabled={busyEndpointId === w.id}
                    style={ghost}
                  >
                    {busyEndpointId === w.id ? "…" : "Rotate secret"}
                  </button>
                  <button
                    onClick={() => toggleWebhookEndpoint(w)}
                    disabled={busyEndpointId === w.id}
                    style={ghost}
                  >
                    {w.is_active ? "Disable" : "Enable"}
                  </button>
                  <button
                    onClick={() => showDeliveries(w.id)}
                    disabled={busyDeliveries}
                    style={ghost}
                  >
                    {deliveriesEndpointId === w.id
                      ? "Hide deliveries"
                      : "Deliveries"}
                  </button>
                  {confirmDeleteEndpointId === w.id ? (
                    <>
                      <span style={{ fontSize: "0.9rem" }}>
                        Delete this endpoint? Its delivery log goes with it.
                      </span>
                      <button
                        onClick={() => deleteWebhookEndpoint(w.id)}
                        disabled={busyEndpointId === w.id}
                        style={ghost}
                      >
                        {busyEndpointId === w.id ? "Deleting…" : "Confirm delete"}
                      </button>
                      <button
                        onClick={() => setConfirmDeleteEndpointId(null)}
                        disabled={busyEndpointId === w.id}
                        style={ghost}
                      >
                        Cancel
                      </button>
                    </>
                  ) : (
                    <button onClick={() => setConfirmDeleteEndpointId(w.id)} style={ghost}>
                      Delete
                    </button>
                  )}
                </div>
                {deliveriesEndpointId === w.id && (
                  <div style={{ marginTop: "0.75rem", borderTop: "1px solid #e5e7eb", paddingTop: "0.75rem" }}>
                    {deliveriesMsg && (
                      <p style={{ color: "#b91c1c", margin: "0 0 0.5rem", fontSize: "0.9rem" }}>{deliveriesMsg}</p>
                    )}
                    {deliveries.length === 0 ? (
                      <p style={{ opacity: 0.6, margin: 0, fontSize: "0.9rem" }}>
                        No deliveries yet.
                      </p>
                    ) : (
                      <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
                        {deliveries.map((d) => (
                          <div
                            key={d.id}
                            style={{ fontSize: "0.85rem", border: "1px solid #e5e7eb", borderRadius: "0.375rem", padding: "0.5rem" }}
                          >
                            <div>
                              <strong>{d.event_type}</strong> · {d.status} ·{" "}
                              {d.attempts} {d.attempts === 1 ? "attempt" : "attempts"}
                              {d.last_status_code !== null &&
                                ` · HTTP ${d.last_status_code}`}
                            </div>
                            <div style={{ opacity: 0.6 }}>
                              {new Date(d.created_at).toLocaleString()}
                              {d.last_error && ` · ${d.last_error}`}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

    </main>
  );
}
