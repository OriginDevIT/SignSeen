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
