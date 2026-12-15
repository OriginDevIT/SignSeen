import { describe, expect, it } from "vitest";
import { renderToString } from "react-dom/server";
import VerifyPage from "./page";
import VerifyPageContent from "./VerifyPageContent";
import {
  MAX_VERIFY_FILE_BYTES,
  VERIFY_REASON_TEXT,
} from "../../lib/api";

describe("VerifyPage", () => {
  it("renders the upload control, the retention promise, and the honest semantics", () => {
    const html = renderToString(<VerifyPage />);
    expect(html).toContain("Verify a signed document");
    expect(html).toContain("Drop a PDF here, or click to choose one");
    expect(html).toContain("PDF only, up to 15 MB.");
    expect(html).toContain("Verify this document");
    // Retention promise, in plain words. (The apostrophe is HTML-
    // escaped in server-rendered output, so assert around it.)
    expect(html).toContain("We don");
    expect(html).toContain("store your document.");
    expect(html).toContain("deleted right away");
    // Honest semantics: a copy verifies as valid; this shows a
    // match with the sealed record, not uniqueness.
    expect(html).toContain("A copy of a sealed document verifies as valid.");
    expect(html).toContain("shows the file matches the sealed record");
    expect(html).not.toContain("proves");
    expect(html).toContain("not that it is the only or original copy.");
    // Rate limits are disclosed up front, before the user hits them.
    expect(html).toContain("one document per minute");
    expect(html).toContain("up to 20 documents per hour");
  });

  it("explains what sealed means, what Valid and Invalid mean, and what to do if Invalid", () => {
    const html = renderToString(<VerifyPage />);
    expect(html).toContain("Sealed means locked");
    expect(html).toContain("A Valid result means the");
    expect(html).toContain("file matches the sealed record.");
    expect(html).toContain("An Invalid result means it does not match");
    expect(html).toContain("ask the sender for a fresh copy of the sealed file.");
  });

  it("renders the site navigation: brand home, Send, no auth links before the account check settles (no separate Home link)", () => {
    const html = renderToString(<VerifyPage />);
    // Brand link home (the wordmark is the Home link), plus the shared navigation links.
    expect(html).toContain('href="/"');
    expect(html).toContain(">SignSeen</a>");
    expect(html).not.toContain(">Home</a>");
    expect(html).toContain('href="/send"');
    expect(html).toContain(">Send a document</a>");
    // No auth links in the server render (the account check has not
    // settled yet, so the header shows no auth links at all, #201).
    expect(html).not.toContain('href="/login"');
    expect(html).not.toContain('href="/signup"');
    expect(html).not.toContain('href="/dashboard"');
  });

  it("caps uploads at 15 MB", () => {
    expect(MAX_VERIFY_FILE_BYTES).toBe(15 * 1024 * 1024);
  });

  it("offers the on-device check, which keeps the file in the browser", () => {
    const html = renderToString(<VerifyPageContent initialMode="local" />);
    expect(html).toContain("Check on this device");
    expect(html).toContain("Verify on this device");
    expect(html).toContain("Your file never leaves this browser.");
    expect(html).toContain("the server never sees your document.");
    expect(html).toContain("How on-device checking works");
    expect(html).toContain("docs/client-side-verification.md");
    // The upload retention promise belongs to the server mode, not
    // to the on-device check.
    expect(html).not.toContain("We don");
    expect(html).not.toContain("deleted right away");
    // The shared semantics still hold in local mode.
    expect(html).toContain(
      "A copy of a sealed document verifies as valid.",
    );
    expect(html).toContain("one document per minute");
  });

  it("defaults to the server upload check", () => {
    const html = renderToString(<VerifyPage />);
    expect(html).toContain("Upload to server");
    expect(html).toContain("Check on this device");
    expect(html).toContain("Verify this document");
    expect(html).not.toContain("Verify on this device");
  });

  it("explains every invalid reason category in plain words", () => {
    expect(Object.keys(VERIFY_REASON_TEXT).sort()).toEqual([
      "chain_broken",
      "file_altered",
      "not_a_signseen_document",
      "seal_mismatch",
    ]);
    for (const text of Object.values(VERIFY_REASON_TEXT)) {
      expect(text.length).toBeGreaterThan(0);
    }
  });
});
