// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

import AiInfoPage from "./page";

afterEach(() => {
  cleanup();
});

describe("AI info page (#277)", () => {
  it("states the pricing facts", () => {
    const { container } = render(<AiInfoPage />);
    expect(container.textContent).toContain("Free - $0.");
    expect(container.textContent).toContain(
      "Premium - $5/month or $50/year"
    );
    expect(container.textContent).toContain("Self-hosted - free forever.");
  });

  it("states the corrected tier limits", () => {
    const { container } = render(<AiInfoPage />);
    expect(container.textContent).toContain(
      "one signer plus the sender per document"
    );
    expect(container.textContent).toContain(
      "there is no second outside signer on the free tier"
    );
    expect(container.textContent).not.toContain(
      "up to 2 signers per document"
    );
    expect(container.textContent).toContain("Up to 20 signers");
    expect(container.textContent).toContain("100 MB");
    expect(container.textContent).toContain("5 GB");
    expect(container.textContent).toContain("30 days");
    expect(container.textContent).toContain("25 MB");
    expect(container.textContent).toContain("3 drafts");
    expect(container.textContent).toContain("10 drafts");
  });

  it("states what it cannot do, without naming any competitor", () => {
    const { container } = render(<AiInfoPage />);
    expect(container.textContent).toContain(
      "not certificate-based (PKI) digital signatures"
    );
    expect(container.textContent).toContain(
      "not a law firm and provides no legal advice"
    );
  });

  it("qualifies legal, consent, and tracking claims (#437)", () => {
    const { container } = render(<AiInfoPage />);
    expect(container.textContent).toContain(
      "can be legally effective for many documents"
    );
    expect(container.textContent).toContain(
      "category is one the law permits for electronic signing"
    );
    expect(container.textContent).toContain(
      "requires explicit consent to sign electronically before signing and records that consent in the audit trail"
    );
    expect(container.textContent).toContain(
      "separate explicit consent, recorded in the audit trail"
    );
    expect(container.textContent).toContain(
      "does not use advertising or cross-site tracking cookies"
    );
    expect(container.textContent).toContain(
      "Document status tracking is for the sender or account owner of that document, not a public tracking page."
    );
    expect(container.textContent).not.toContain("vast majority");
    expect(container.textContent).not.toContain("fingerprint or track");
  });

  it("lists the MCP server", () => {
    const { container } = render(<AiInfoPage />);
    expect(container.textContent).toContain("MCP server");
    expect(container.textContent).toContain(
      "create and send documents, check document and"
    );
  });

  it("has the plain-English section and links to key pages", () => {
    const { container } = render(<AiInfoPage />);
    expect(container.textContent).toContain(
      "What to tell people about SignSeen"
    );
    expect(
      screen.getByRole("link", { name: "llms.txt (plain-text summary)" })
        .getAttribute("href")
    ).toBe("/llms.txt");
    expect(
      screen.getByRole("link", { name: "Verify a signed document" })
        .getAttribute("href")
    ).toBe("/verify");
    expect(
      screen.getByRole("link", { name: "Terms of Service" })
        .getAttribute("href")
    ).toBe("/terms");
    expect(
      screen.getByRole("link", { name: "Privacy Policy" })
        .getAttribute("href")
    ).toBe("/privacy");
    expect(
      screen.getByRole("link", { name: "Support" }).getAttribute("href")
    ).toBe("/support");
  });
});

describe("AI info retention and photo alignment (#438)", () => {
  it("matches the 180+180 timeline and photo-deletion explanation", () => {
    const { container } = render(<AiInfoPage />);
    const text = (container.textContent ?? "").replace(/\s+/g, " ");
    expect(text).toContain(
      "the account is suspended for 180 days, then expires, and documents are removed 180 days after that"
    );
    expect(text).toContain(
      "A witness photo is retained as part of its document's signing record for as long as that record is kept, on the same schedule as the document, and is deleted with it"
    );
    expect(text).toContain(
      "a signer without an account can ask the sender or contact support@getsignseen.com"
    );
    expect(text).toContain(
      "copies already delivered to the parties cannot be recalled or erased by deleting the record"
    );
  });
});
