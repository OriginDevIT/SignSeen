"use client";

import { useEffect, useState } from "react";
import { listSsoProviders, ssoLoginUrl, type SsoProviderInfo } from "../lib/api";

const button: React.CSSProperties = {
  display: "block",
  padding: "0.8rem",
  fontSize: "1rem",
  textAlign: "center",
  textDecoration: "none",
  border: "1px solid #ccc",
  borderRadius: "0.375rem",
  background: "#fff",
  color: "#111",
  cursor: "pointer",
  boxSizing: "border-box",
};

/**
 * "Continue with <organisation>" buttons for single sign-on (#263).
 *
 * Renders nothing when no providers are configured, or when the
 * provider list cannot be fetched - the integration must never
 * break the password form.
 */
export default function SsoSignIn() {
  const [providers, setProviders] = useState<SsoProviderInfo[] | null>(null);

  useEffect(() => {
    let cancelled = false;
    listSsoProviders()
      .then((list) => {
        if (!cancelled) setProviders(list);
      })
      .catch(() => {
        if (!cancelled) setProviders([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (!providers || providers.length === 0) return null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}>
      {providers.map((provider) => (
        <a key={provider.id} href={ssoLoginUrl(provider.id)} style={button}>
          Continue with {provider.name}
        </a>
      ))}
    </div>
  );
}
