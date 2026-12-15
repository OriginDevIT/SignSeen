"use client";

/**
 * Unchecked auto-renewal acknowledgment shown before premium
 * payment (#432). The wording states the price, the renewal
 * interval, online cancellation, and the refund terms, matching
 * the confirmation email and the Terms of Service.
 */
export default function AutoRenewalAcknowledgment({
  plan,
  checked,
  onChange,
}: {
  plan: "monthly" | "annual" | "both";
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  const terms =
    plan === "annual"
      ? "Premium is $50/year and renews automatically every year at $50 until I cancel."
      : plan === "monthly"
        ? "Premium is $5/month and renews automatically every month at $5 until I cancel."
        : "Premium renews automatically at the price of the plan I choose - $50 every year on the annual plan or $5 every month on the monthly plan - until I cancel.";
  return (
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
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        style={{ marginTop: "0.2rem" }}
      />
      <span>
        I understand {terms} I can cancel online at any time from the
        account page through Manage billing; cancelling stops future
        renewals and Premium continues until the end of the current
        paid period. Except where required by law, payments are
        non-refundable.
      </span>
    </label>
  );
}
