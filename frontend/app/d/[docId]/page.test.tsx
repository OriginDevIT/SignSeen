// @vitest-environment jsdom
import { Suspense } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import TrackDocumentPage from "./page";
import {
  getDocument,
  getDocumentReminders,
  setRemindersEnabled,
  verifyStoredDocument,
  type DocumentInfo,
} from "../../../lib/api";

vi.mock("../../../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../../lib/api")>();
  return {
    ...actual,
    getDocument: vi.fn(),
    getDocumentReminders: vi.fn(),
    setRemindersEnabled: vi.fn(),
    verifyStoredDocument: vi.fn(),
  };
});

const mockedGetDocument = vi.mocked(getDocument);
const mockedGetDocumentReminders = vi.mocked(getDocumentReminders);
const mockedSetRemindersEnabled = vi.mocked(setRemindersEnabled);
const mockedVerifyStoredDocument = vi.mocked(verifyStoredDocument);

const PENDING_DOC: DocumentInfo = {
  id: "doc-1",
  title: "Test document",
  status: "pending",
  sender_email: "sender@example.com",
  original_file: null,
  signed_file: null,
  signing_mode: "parallel",
  photo_required: false,
  signing_deadline: "2026-12-20T23:59:59Z",
  reminders_enabled: true,
  signing_url: "https://example.com/s/token-1",
  sessions: [
    {
      id: "sess-1",
      signer_name: "Signer One",
      signer_email: "signer@example.com",
      status: "pending",
      order: 0,
      signed_at: null,
    },
  ],
  created_at: "2026-11-21T13:00:00Z",
  updated_at: "2026-11-21T13:00:00Z",
};

const SIGNED_DOC: DocumentInfo = {
  ...PENDING_DOC,
  status: "signed",
  signed_file: "/api/documents/doc-1/files/signed/?download_token=tok",
  signing_url: null,
  sessions: [{ ...PENDING_DOC.sessions![0], status: "signed" }],
};

function renderPage() {
  // The page unwraps its route params with React's use(). A plain
  // resolved promise suspends and its retry never flushes in this
  // vitest/jsdom environment, so pass a promise already marked
  // resolved - use() reads the status/value fields it attaches to
  // thenables and returns synchronously. The boundary stays: the
  // page suspends in production until the params resolve.
  const params = Promise.resolve({ docId: "doc-1" }) as Promise<{
    docId: string;
  }> & { status?: string; value?: { docId: string } };
  params.status = "fulfilled";
  params.value = { docId: "doc-1" };
  return render(
    <Suspense fallback={null}>
      <TrackDocumentPage params={params} />
    </Suspense>
  );
}

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

// Reminder history is sender-only: by default the endpoint 403s,
// so the section stays hidden unless a test opts in.
beforeEach(() => {
  mockedGetDocumentReminders.mockRejectedValue(new Error("forbidden"));
});

describe("TrackDocumentPage branding", () => {
  it("shows the SignSeen brand header linking home", async () => {
    mockedGetDocument.mockResolvedValue(PENDING_DOC);
    renderPage();

    await waitFor(() =>
      expect(screen.getByRole("link", { name: "SignSeen" })).toBeTruthy()
    );
    expect(
      screen.getByRole("link", { name: "SignSeen" }).getAttribute("href")
    ).toBe("/");
  });

  it("shows the brand header on the not-found state", async () => {
    mockedGetDocument.mockRejectedValue(new Error("Not found"));
    renderPage();

    await waitFor(() =>
      expect(screen.getByText("Document not found")).toBeTruthy()
    );
    expect(
      screen.getByRole("link", { name: "SignSeen" }).getAttribute("href")
    ).toBe("/");
  });

  it("shows the shared site navigation, with no separate Home link (#164)", async () => {
    mockedGetDocument.mockResolvedValue(PENDING_DOC);
    renderPage();

    await waitFor(() =>
      expect(
        screen.getByRole("link", { name: "Send a document" })
      ).toBeTruthy()
    );
    expect(screen.queryByRole("link", { name: "Home" })).toBeNull();
    expect(
      screen
        .getByRole("link", { name: "Send a document" })
        .getAttribute("href")
    ).toBe("/send");
    expect(screen.getByRole("link", { name: "Log in" })).toBeTruthy();
  });
});

describe("TrackDocumentPage navigation", () => {
  it("links back to the dashboard and to sending another document", async () => {
    mockedGetDocument.mockResolvedValue(PENDING_DOC);
    renderPage();

    await waitFor(() =>
      expect(
        screen.getByRole("link", { name: "View in dashboard" })
      ).toBeTruthy()
    );
    expect(
      screen
        .getByRole("link", { name: "View in dashboard" })
        .getAttribute("href")
    ).toBe("/dashboard");
    expect(
      screen
        .getByRole("link", { name: "Send another document" })
        .getAttribute("href")
    ).toBe("/send");
  });

  it("shows the same navigation on a signed document", async () => {
    mockedGetDocument.mockResolvedValue({
      ...PENDING_DOC,
      status: "signed",
      signed_file: "/api/documents/doc-1/files/signed/?download_token=tok",
      signing_url: null,
      sessions: [
        { ...PENDING_DOC.sessions![0], status: "signed" },
      ],
    });
    renderPage();

    await waitFor(() =>
      expect(
        screen.getByRole("link", { name: "View in dashboard" })
      ).toBeTruthy()
    );
    expect(
      screen
        .getByRole("link", { name: "Send another document" })
        .getAttribute("href")
    ).toBe("/send");
  });

  it("shows the signed date and time next to a signed signer, and none for a pending one", async () => {
    const signedAt = "2026-11-21T13:24:14Z";
    mockedGetDocument.mockResolvedValue({
      ...PENDING_DOC,
      status: "signed",
      signed_file: "/api/documents/doc-1/files/signed/?download_token=tok",
      signing_url: null,
      sessions: [
        { ...PENDING_DOC.sessions![0], status: "signed", signed_at: signedAt },
        {
          id: "sess-2",
          signer_name: "Signer Two",
          signer_email: "two@example.com",
          status: "pending",
          order: 1,
          signed_at: null,
        },
      ],
    });
    renderPage();

    const rendered = new Date(signedAt).toLocaleString();
    await waitFor(() =>
      expect(document.body.textContent).toContain(`signed - ${rendered}`)
    );
    expect(document.body.textContent).toContain("pending");
    // The pending row carries no timestamp.
    expect(document.body.textContent).not.toContain(`pending - ${rendered}`);
  });

  it("shows the signer email when no signer name is available (#143)", async () => {
    mockedGetDocument.mockResolvedValue({
      ...PENDING_DOC,
      sessions: [
        {
          id: "sess-1",
          signer_name: "",
          signer_email: "noname@example.com",
          status: "pending",
          order: 0,
          signed_at: null,
        },
        {
          id: "sess-2",
          signer_name: "",
          signer_email: "",
          status: "pending",
          order: 1,
          signed_at: null,
        },
      ],
    });
    renderPage();

    await waitFor(() =>
      expect(document.body.textContent).toContain("noname@example.com")
    );
    // With neither a name nor an email, the row still reads "Signer".
    expect(document.body.textContent).toContain("2. Signer");
  });

  it("the signed-PDF link prompts a download instead of opening a new tab (#122)", async () => {
    mockedGetDocument.mockResolvedValue({
      ...PENDING_DOC,
      status: "signed",
      signed_file: "/api/documents/doc-1/files/signed/?download_token=tok",
      signing_url: null,
      sessions: [
        { ...PENDING_DOC.sessions![0], status: "signed" },
      ],
    });
    renderPage();

    const link = await screen.findByRole("link", {
      name: "Download signed PDF",
    });
    // The real mediaUrl prepends the API base in this test env.
    expect(link.getAttribute("href")).toContain("/api/documents/doc-1/files/signed/?download_token=tok");
    expect(link.hasAttribute("download")).toBe(true);
    expect(link.getAttribute("target")).toBeNull();
  });
});

describe("TrackDocumentPage verify button (#212)", () => {
  it("hides the button on a pending document", async () => {
    mockedGetDocument.mockResolvedValue(PENDING_DOC);
    renderPage();

    await waitFor(() =>
      expect(
        screen.getByRole("link", { name: "View in dashboard" })
      ).toBeTruthy()
    );
    expect(
      screen.queryByRole("button", { name: "Verify this document" })
    ).toBeNull();
  });

  it("shows a valid verdict for a sealed document", async () => {
    mockedGetDocument.mockResolvedValue(SIGNED_DOC);
    mockedVerifyStoredDocument.mockResolvedValue({
      valid: true,
      document_title: "Test document",
      signed_at: "2026-11-21T13:24:14Z",
      signer_count: 1,
    });
    renderPage();

    const button = await screen.findByRole("button", {
      name: "Verify this document",
    });
    fireEvent.click(button);

    await waitFor(() =>
      expect(document.body.textContent).toContain(
        "Valid - this is a genuine document sealed by SignSeen."
      )
    );
    expect(mockedVerifyStoredDocument).toHaveBeenCalledWith("doc-1");
  });

  it("shows the reason text for an invalid verdict", async () => {
    mockedGetDocument.mockResolvedValue(SIGNED_DOC);
    mockedVerifyStoredDocument.mockResolvedValue({
      valid: false,
      reason: "file_altered",
    });
    renderPage();

    fireEvent.click(
      await screen.findByRole("button", { name: "Verify this document" })
    );

    await waitFor(() =>
      expect(document.body.textContent).toContain(
        "Invalid - this file could not be verified as a document sealed by SignSeen."
      )
    );
    expect(document.body.textContent).toContain(
      "This file was changed after it was sealed."
    );
  });

  it("shows the error when the check fails", async () => {
    mockedGetDocument.mockResolvedValue(SIGNED_DOC);
    mockedVerifyStoredDocument.mockRejectedValue(
      new Error("You can only validate one document per minute.")
    );
    renderPage();

    fireEvent.click(
      await screen.findByRole("button", { name: "Verify this document" })
    );

    await waitFor(() =>
      expect(document.body.textContent).toContain(
        "You can only validate one document per minute."
      )
    );
  });
});

describe("TrackDocumentPage deadline and reminders (#266)", () => {
  it("shows the signing deadline on a pending document", async () => {
    mockedGetDocument.mockResolvedValue(PENDING_DOC);
    renderPage();

    await waitFor(() =>
      expect(screen.getByText("Signing deadline")).toBeTruthy()
    );
    expect(document.body.textContent).toContain("12/20/2026");
  });

  it("hides the reminder section when the sender cannot see it", async () => {
    mockedGetDocument.mockResolvedValue(PENDING_DOC);
    renderPage();

    await waitFor(() =>
      expect(screen.getByText("Signing deadline")).toBeTruthy()
    );
    expect(screen.queryByText("Reminders")).toBeNull();
  });

  it("shows reminder history and toggles reminders off", async () => {
    mockedGetDocument.mockResolvedValue(PENDING_DOC);
    mockedGetDocumentReminders.mockResolvedValue({
      document_id: "doc-1",
      reminders_enabled: true,
      signing_deadline: "2026-12-20T23:59:59Z",
      reminders: [
        {
          id: "rem-1",
          session_id: "sess-1",
          signer_name: "Signer One",
          signer_email: "signer@example.com",
          milestone: "7d",
          sent_to: "signer@example.com",
          sent_at: "2026-12-13T10:00:00Z",
        },
      ],
    });
    mockedSetRemindersEnabled.mockResolvedValue({
      document_id: "doc-1",
      reminders_enabled: false,
    });
    renderPage();

    await waitFor(() =>
      expect(screen.getByText("Reminders")).toBeTruthy()
    );
    expect(document.body.textContent).toContain("7 days before");
    const toggle = screen.getByRole("checkbox", {
      name: /Send automatic reminders/,
    });
    expect(toggle).toBeTruthy();
    fireEvent.click(toggle);

    await waitFor(() =>
      expect(mockedSetRemindersEnabled).toHaveBeenCalledWith(
        "doc-1",
        false,
        null
      )
    );
  });
});

describe("TrackDocumentPage trimmed anonymous payload (#318)", () => {
  it("renders progress without sender or signer identity", async () => {
    mockedGetDocument.mockResolvedValue({
      id: "doc-1",
      title: "Test document",
      status: "signed",
      signing_deadline: "2026-12-20T23:59:59Z",
      sessions: [
        { order: 0, status: "signed", signed_at: "2026-11-21T14:00:00Z" },
      ],
      created_at: "2026-11-21T13:00:00Z",
      updated_at: "2026-11-21T13:00:00Z",
    } as DocumentInfo);
    renderPage();

    await waitFor(() =>
      expect(screen.getByText("Test document")).toBeTruthy()
    );
    expect(screen.queryByText("Sent by")).toBeNull();
    expect(document.body.textContent).toContain("1. Signer");
    expect(document.body.textContent).not.toContain("@example.com");
    expect(screen.queryByRole("link", { name: "Download signed PDF" })).toBeNull();
  });
});
