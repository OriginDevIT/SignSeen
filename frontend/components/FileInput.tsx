"use client";

import { useRef } from "react";

/**
 * A file input styled like the rest of the site's forms: a button that
 * opens the picker, plus the chosen file's name (or "No file chosen").
 * The native input is visually hidden but not display:none, so a
 * `required` input still blocks submit and the picker still opens
 * from keyboard focus. Matches the verify page's hidden-input pattern
 * (#199).
 */
export default function FileInput({
  id,
  accept,
  disabled,
  required,
  buttonLabel,
  buttonStyle,
  fileName,
  onChange,
}: {
  id: string;
  accept: string;
  disabled?: boolean;
  required?: boolean;
  buttonLabel: string;
  buttonStyle?: React.CSSProperties;
  fileName?: string | null;
  onChange: (file: File | null) => void;
}) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  return (
    <span
      style={{
        display: "flex",
        gap: "0.5rem",
        alignItems: "center",
        flexWrap: "wrap",
      }}
    >
      <button
        type="button"
        disabled={disabled}
        onClick={() => inputRef.current?.click()}
        style={{
          padding: "0.6rem 0.9rem",
          fontSize: "0.95rem",
          fontWeight: 600,
          color: "#fff",
          background: "#111827",
          border: "none",
          borderRadius: 8,
          cursor: disabled ? "not-allowed" : "pointer",
          opacity: disabled ? 0.5 : 1,
          whiteSpace: "nowrap",
          ...buttonStyle,
        }}
      >
        {buttonLabel}
      </button>
      <span
        style={{ fontSize: "0.9rem", opacity: 0.7, overflowWrap: "anywhere" }}
      >
        {fileName ?? "No file chosen"}
      </span>
      <input
        ref={inputRef}
        id={id}
        type="file"
        accept={accept}
        disabled={disabled}
        required={required}
        aria-label={buttonLabel}
        onChange={(e) => onChange(e.target.files?.[0] ?? null)}
        style={{
          position: "absolute",
          width: 1,
          height: 1,
          opacity: 0,
          overflow: "hidden",
        }}
      />
    </span>
  );
}
