import { describe, expect, it } from "vitest";
import { renderToString } from "react-dom/server";
import TermsPage from "./page";

describe("TermsPage premium list (#187)", () => {
  it("names the premium-only features: 20 signers, sequential signing, photo-required, expiry alerts, 10 drafts", () => {
    const html = renderToString(<TermsPage />);
    expect(html).toContain("up to 20 signers");
    expect(html).toContain("per document with sequential signing");
    expect(html).toContain("the option to require a");
    expect(html).toContain("witness photo");
    expect(html).toContain("status tracking and expiry alerts");
    expect(html).toContain("10 drafts instead of 3 on the free tier");
  });
});

describe("TermsPage regulated data and breach notification (#435)", () => {
  it("prohibits HIPAA PHI unless a BAA is in place and states BAAs are not offered by default", () => {
    const html = renderToString(<TermsPage />).replace(/\s+/g, " ");
    expect(html).toContain("do not submit protected health information (PHI)");
    expect(html).toContain("unless a business associate agreement (BAA) covering that use is in place");
    expect(html).toContain("Business associate agreements are not offered by default");
    expect(html).toContain("unless a separate written agreement provides otherwise, the hosted service must not be used for PHI");
  });

  it("addresses other highly sensitive data and sender responsibility in acceptable use", () => {
    const html = renderToString(<TermsPage />).replace(/\s+/g, " ");
    expect(html).toContain("submit regulated or highly sensitive data in violation of the regulated-data rule below");
    expect(html).toContain("full payment-card numbers, financial account credentials, passwords, and government-issued identification numbers");
    expect(html).toContain("As the sender, you are responsible for deciding what your documents contain and whether submitting them is lawful");
  });

  it("states breach notification process, recipients, and timing without undue delay", () => {
    const html = renderToString(<TermsPage />).replace(/\s+/g, " ");
    expect(html).toContain("if we confirm a security incident involving unauthorized access to, or unauthorized disclosure of, personal information or documents");
    expect(html).toContain("we will notify the affected account holders");
    expect(html).toContain("without undue delay after confirmation");
    expect(html).toContain("the nature of the incident, the categories of information affected, the measures taken or planned, and how to contact us");
    expect(html).toContain("any notifications to regulators that the law requires of us as operator");
    expect(html).toContain("assess and meet any notification duties you owe to your signers");
    expect(html).not.toContain("72 hours");
  });
});

describe("TermsPage summary and contents (#189)", () => {
  it("renders a plain-language summary covering the service, tiers, verification, and governing law", () => {
    const html = renderToString(<TermsPage />);
    expect(html).toContain("In short");
    expect(html).toContain("electronic signature service");
    expect(html).toContain("photographic witness");
    expect(html).toContain("The free tier covers one document");
    expect(html).toContain("$5/month or $50/year");
    expect(html).toContain("check a sealed document");
    expect(html).toContain("public verify page");
    expect(html).toContain("laws of the State of Illinois");
  });

  it("renders a contents list linking to all 11 sections", () => {
    const html = renderToString(<TermsPage />);
    for (let n = 1; n <= 11; n++) {
      expect(html).toContain(`href="#section-${n}"`);
      expect(html).toContain(`id="section-${n}"`);
    }
    expect(html).toContain("4. Plans, billing, and the account lifecycle");
    expect(html).toContain("10. General");
  });
});

describe("TermsPage liability cap and release (#431)", () => {
  it("caps aggregate liability at amounts paid in the last 12 months", () => {
    const html = renderToString(<TermsPage />).replace(/\s+/g, " ");
    expect(html).toContain(
      "WILL NOT EXCEED THE TOTAL AMOUNTS YOU PAID US FOR THE SERVICE DURING THE 12 MONTHS IMMEDIATELY BEFORE THE EVENT GIVING RISE TO THE CLAIM",
    );
    expect(html).toContain(
      "IF YOU PAID NOTHING FOR THE SERVICE DURING THAT 12-MONTH PERIOD, OUR TOTAL AGGREGATE LIABILITY IS ZERO",
    );
  });

  it("excepts fraud, willful misconduct, and liability that cannot be limited by law", () => {
    const html = renderToString(<TermsPage />).replace(/\s+/g, " ");
    expect(html).toContain(
      "THE LIMITS AND EXCLUSIONS IN THIS SECTION DO NOT APPLY TO LIABILITY FOR FRAUD OR WILLFUL MISCONDUCT, OR TO ANY LIABILITY THAT CANNOT BE LIMITED OR EXCLUDED BY LAW",
    );
    expect(html).toContain(
      "THIS RELEASE DOES NOT APPLY TO LIABILITY FOR FRAUD OR WILLFUL MISCONDUCT, OR TO ANY LIABILITY THAT CANNOT BE RELEASED OR LIMITED BY LAW",
    );
  });

  it("scopes the release to sender and signer disputes, signature validity, document loss, service failure, and audit-record reliance", () => {
    const html = renderToString(<TermsPage />).replace(/\s+/g, " ");
    expect(html).toContain("ANY DISPUTE BETWEEN A SENDER AND A SIGNER");
    expect(html).toContain("THE VALIDITY OR ENFORCEABILITY OF ANY SIGNATURE");
    expect(html).toContain("THE LOSS OR UNAVAILABILITY OF ANY DOCUMENT");
    expect(html).toContain("ANY INTERRUPTION, SUSPENSION, OR FAILURE OF THE SERVICE");
    expect(html).toContain("RELIANCE ON THE AUDIT RECORD");
  });

  it("has no absolute or no-carve-out rhetoric and no arbitration or class-action waiver", () => {
    const html = renderToString(<TermsPage />).replace(/\s+/g, " ");
    expect(html).not.toContain("THIS LIMIT IS ABSOLUTE");
    expect(html).not.toContain("NO CARVE-OUT");
    expect(html.toLowerCase()).not.toContain("arbitration");
    expect(html.toLowerCase()).not.toContain("class action");
    expect(html.toLowerCase()).not.toContain("class-action");
  });
});

describe("TermsPage tracking disclosure (#433)", () => {
  it("says tracking details are sender-only and a bare link shows none", () => {
    const html = renderToString(<TermsPage />);
    expect(html).toContain(
      "Document tracking details are available only to the sender account holder or a sender holding the document’s draft token"
    );
    expect(html).toContain(
      "a bare tracking link does not show the document title, status, dates, or signer details"
    );
  });
});
