// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";

vi.mock("next/navigation", () => ({
  useParams: () => ({ token: "tok-1" }),
}));

vi.mock("../../../../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../../../lib/api")>();
  return {
    ...actual,
    getSession: vi.fn(),
    getDocument: vi.fn(),
    getSessionEvents: vi.fn(),
    submitSignature: vi.fn(),
    sessionPageUrl: vi.fn((_token: string, page: number) => `/page-${page}.png`),
    sessionDocumentUrl: vi.fn(() => "/document.pdf"),
    mediaUrl: vi.fn((u: string | null) => u),
  };
});

import { getSession, submitSignature } from "../../../../lib/api";

// The draw pads are canvas-based; jsdom has no 2d context, so the
// stub stands in with a handle that reports ink and hands back a
// fixed data URL - enough to exercise capture and reuse.
vi.mock("../../../../components/SignaturePad", async () => {
  const React = await import("react");
  const Stub = React.forwardRef((_props: { height?: number }, ref) => {
    React.useImperativeHandle(ref, () => ({
      clear: () => {},
      isEmpty: () => false,
      toDataURL: () => "data:image/png;base64,stubpad",
    }));
    return <div data-testid="stub-pad">stub pad</div>;
  });
  return { default: Stub };
});

import EmbedSignPage from "./page";

const SESSION = {
  id: "sess-1",
  document: "doc-1",
  document_title: "Contract",
  document_status: "pending",
  photo_required: false,
  sender_email: "owner@example.com",
  token: null,
  signer_name: "Alice",
  signer_email: "alice@example.com",
  status: "pending",
  order: 0,
  usable: true,
  waiting: false,
  branding: { name: "", color: "", logo: null },
  expires_at: "2026-12-11T00:00:00Z",
  created_at: "2026-11-11T00:00:00Z",
  signing_url: null,
  fields: [],
  completed_fields: [],
};

/** Messages the ceremony posted to the parent window. */
function postedMessages(postSpy: ReturnType<typeof vi.spyOn>) {
  return postSpy.mock.calls.map((call) => call[0]);
}

function acceptAssent() {
  for (const name of [
    /I agree to the Terms of Service and Privacy Policy/,
    /I consent to sign this document electronically/,
    /I confirm that I am 18 years of age or older/,
  ]) {
    fireEvent.click(screen.getByRole("checkbox", { name }));
  }
}

describe("EmbedSignPage (#262)", () => {
  let postSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    // Events are delivered only to a valid parent origin: an https
    // host origin in the embed URL, never `*`.
    window.history.replaceState(
      {},
      "",
      "/embed/s/tok-1?parent=https://app.example.com"
    );
    postSpy = vi.spyOn(window, "postMessage").mockImplementation(() => {});
    vi.mocked(getSession).mockResolvedValue(SESSION as never);
  });

  afterEach(() => {
    cleanup();
    postSpy.mockRestore();
    vi.clearAllMocks();
  });

  it("renders the ceremony without site chrome", async () => {
    render(<EmbedSignPage />);
    await screen.findByText("Contract");
    // No site header navigation and no continue-on-your-phone QR:
    // the host page owns the surrounding chrome and device flow.
    expect(screen.queryByText("Send a document")).toBeNull();
    expect(screen.queryByText("Continue on your phone")).toBeNull();
    expect(screen.getByText("Start signing")).toBeTruthy();
  });

  it("posts ready and step events, and no event carries the token", async () => {
    render(<EmbedSignPage />);
    await screen.findByText("Contract");
    const messages = postedMessages(postSpy);
    expect(messages).toContainEqual({ type: "signseen:ready" });
    // Every event is addressed to the validated parent origin.
    for (const call of postSpy.mock.calls) {
      expect(call[1]).toBe("https://app.example.com");
    }
    expect(messages).toContainEqual({ type: "signseen:step", step: "intro" });
    // The token is the bearer credential: it must never appear in
    // an event payload, whatever the host page does with events.
    for (const message of messages) {
      expect(JSON.stringify(message)).not.toContain("tok-1");
    }
    // Resize rides with the step so the host can size the iframe.
    expect(messages).toContainEqual(
      expect.objectContaining({ type: "signseen:resize" })
    );
  });

  it("posts a step event when the signer moves to the sign step", async () => {
    render(<EmbedSignPage />);
    await screen.findByText("Contract");
    postSpy.mockClear();
    acceptAssent();
    fireEvent.click(screen.getByText("Start signing"));
    await screen.findByText("Sign to seal the document");
    expect(postedMessages(postSpy)).toContainEqual({
      type: "signseen:step",
      step: "sign",
    });
  });

  it("posts a signed event with the seal, and no account upsell", async () => {
    vi.mocked(submitSignature).mockResolvedValue({
      status: "signed",
      document_final: true,
      document: {},
      audit_seal: "abc123",
      chain_valid: true,
    } as never);
    render(<EmbedSignPage />);
    await screen.findByText("Contract");
    acceptAssent();
    fireEvent.click(screen.getByText("Start signing"));
    await screen.findByText("Sign to seal the document");
    fireEvent.click(screen.getByText("Looks good - continue"));
    await screen.findByText("2. Seen - snap a witness photo");
    fireEvent.click(screen.getByText("Skip photo & submit"));
    await screen.findByText("Signed. Seen. Sealed.");
    const messages = postedMessages(postSpy);
    expect(messages).toContainEqual({
      type: "signseen:signed",
      document_final: true,
      audit_seal: "abc123",
      chain_valid: true,
    });
    for (const message of messages) {
      expect(JSON.stringify(message)).not.toContain("tok-1");
    }
    // No account upsell in the embedded done view.
    expect(screen.queryByText("Create a free account")).toBeNull();
  });

  it("posts an error event when the session cannot load", async () => {
    vi.mocked(getSession).mockRejectedValue(new Error("gone"));
    render(<EmbedSignPage />);
    await screen.findByText("This link is no longer active");
    const messages = postedMessages(postSpy);
    expect(messages).toContainEqual(
      expect.objectContaining({ type: "signseen:error" })
    );
    for (const message of messages) {
      expect(JSON.stringify(message)).not.toContain("tok-1");
    }
  });
  it("posts nothing when the parent origin is missing or insecure", async () => {
    window.history.replaceState({}, "", "/embed/s/tok-1");
    render(<EmbedSignPage />);
    await screen.findByText("Contract");
    expect(postSpy).not.toHaveBeenCalled();
    cleanup();
    window.history.replaceState(
      {},
      "",
      "/embed/s/tok-1?parent=http://app.example.com"
    );
    render(<EmbedSignPage />);
    await screen.findByText("Contract");
    expect(postSpy).not.toHaveBeenCalled();
  });

});
