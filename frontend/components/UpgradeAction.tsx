"use client";

import { useState, type ReactNode } from "react";
import AutoRenewalAcknowledgment from "./AutoRenewalAcknowledgment";

// The upgrade call-to-action inside a premium notice: a logged-in user
// starts checkout (through the caller's handler); an anonymous visitor
// goes to account creation. Renders as an inline link in both cases.
//
// Inline upgrades are the annual plan. Before payment the
// auto-renewal acknowledgment (#432) must be checked: clicking the
// link opens a dialog with the unchecked acknowledgment, and only
// Continue - enabled once it is checked - calls onUpgrade(true).
export default function UpgradeAction({
  loggedIn,
  onUpgrade,
  children,
}: {
  loggedIn: boolean;
  onUpgrade: (autoRenewalAcknowledged: boolean) => void;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const [acknowledged, setAcknowledged] = useState(false);
  const style = {
    background: "none",
    border: "none",
    padding: 0,
    margin: 0,
    font: "inherit",
    color: "inherit",
    textDecoration: "underline",
    cursor: "pointer",
  } as const;
  if (!loggedIn) {
    return (
      <a href="/signup" style={style}>
        {children}
      </a>
    );
  }
  const close = () => {
    setOpen(false);
    setAcknowledged(false);
  };
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        style={style}
      >
        {children}
      </button>
      {open && (
        <span
          role="dialog"
          aria-modal="true"
          aria-label="Premium auto-renewal terms"
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(0, 0, 0, 0.45)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 50,
            padding: "1rem",
          }}
        >
          <span
            style={{
              background: "#fff",
              color: "#111",
              borderRadius: "0.5rem",
              padding: "1.25rem",
              maxWidth: "28rem",
              display: "flex",
              flexDirection: "column",
              gap: "0.9rem",
              textAlign: "left",
            }}
          >
            <strong>Premium - $50/year</strong>
            <AutoRenewalAcknowledgment
              plan="annual"
              checked={acknowledged}
              onChange={setAcknowledged}
            />
            <span
              style={{
                display: "flex",
                gap: "0.5rem",
                justifyContent: "flex-end",
              }}
            >
              <button
                type="button"
                onClick={close}
                style={{
                  padding: "0.6rem 1rem",
                  border: "none",
                  borderRadius: "0.375rem",
                  background: "#f3f4f6",
                  color: "#111",
                  cursor: "pointer",
                }}
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={!acknowledged}
                onClick={() => {
                  close();
                  onUpgrade(true);
                }}
                style={{
                  padding: "0.6rem 1rem",
                  border: "none",
                  borderRadius: "0.375rem",
                  background: "#2563eb",
                  color: "#fff",
                  cursor: acknowledged ? "pointer" : "not-allowed",
                  opacity: acknowledged ? 1 : 0.6,
                }}
              >
                Continue to payment
              </button>
            </span>
          </span>
        </span>
      )}
    </>
  );
}
