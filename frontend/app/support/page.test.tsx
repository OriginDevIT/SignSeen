// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { renderToString } from "react-dom/server";

import SupportPage from "./page";

describe("SupportPage site navigation (#164)", () => {
  it("renders the shared navigation above the support content", () => {
    const html = renderToString(<SupportPage />);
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
    expect(html).toContain("Support");
  });
});

describe("SupportPage retention and photo deletion (#438)", () => {
  it("states the 180-day suspension and removal 180 days after expiry", () => {
    const html = renderToString(<SupportPage />).replace(/\s+/g, " ");
    expect(html).toContain(
      "the account is suspended for 180 days, then expires, and stored documents are removed 180 days after expiry"
    );
  });

  it("explains counterparty copies and deletion-request routing", () => {
    const html = renderToString(<SupportPage />).replace(/\s+/g, " ");
    expect(html).toContain(
      "signing record and is deleted when that record is deleted"
    );
    expect(html).toContain("The sender can delete the document from their dashboard");
    expect(html).toContain(
      "a signer without an account can ask the sender, or contact support@getsignseen.com"
    );
    expect(html).toContain(
      "copies already delivered to the sender, the signer, or anyone they shared it with cannot be recalled or erased by deleting the record here"
    );
  });
});
