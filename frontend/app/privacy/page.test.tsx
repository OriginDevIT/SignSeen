// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { renderToString } from "react-dom/server";

import PrivacyPage from "./page";

describe("Privacy page tracking disclosure (#433)", () => {
  it("says tracking details are sender-only and a bare link shows none", () => {
    const html = renderToString(<PrivacyPage />);
    expect(html).toContain(
      "are shown only to the sender account holder or a sender holding the document’s draft token"
    );
    expect(html).toContain(
      "A bare tracking link shows none of those details, and signer sealed-copy emails do not carry a tracking link"
    );
    expect(html).not.toContain(
      "Anyone with a document’s tracking link can see"
    );
  });
});

describe("Privacy page operator-access disclosure (#375)", () => {
  it("states the encryption limits and operator access plainly", () => {
    const html = renderToString(<PrivacyPage />);
    expect(html).toContain(
      "encryption at rest provided by that infrastructure; this is not application-level encryption, and SignSeen is not end-to-end encrypted"
    );
    expect(html).toContain(
      "the operator of the hosted service is technically able to access stored documents and witness photos"
    );
    expect(html).toContain(
      "that access is used only to operate, secure, and support the service. Documents are never sold or reviewed for any other purpose"
    );
    expect(html).toContain(
      "self-hosting the open-source software makes you your own operator"
    );
  });
});

describe("Privacy page Google sign-in disclosure (#209)", () => {
  it("says Google sign-in provides the verified email and, for a new account, the name", () => {
    const html = renderToString(<PrivacyPage />);
    expect(html).toContain(
      "Google provides your verified email address and, for a new account, your name"
    );
    expect(html).toContain("an optional name you can add or change on your profile page");
  });
});
