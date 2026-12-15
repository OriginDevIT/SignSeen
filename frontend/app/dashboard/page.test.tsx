// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import DashboardPage from "./page";
import {
  deleteDocument,
  getAuthToken,
  getBranding,
  listApiKeys,
  listWebhooks,
  logout,
  myAccount,
  myDashboard,
  startCheckout,
} from "../../lib/api";

vi.mock("next/navigation", () => {
  // The page's load effect depends on the router object, so it must
  // be referentially stable across renders (as the real router is) -
  // a fresh object per call would re-run the effect every render.
  const router = { replace: vi.fn(), push: vi.fn() };
  return { useRouter: () => router };
});

vi.mock("../../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/api")>();
  return {
    ...actual,
    getAuthToken: vi.fn(),
    myAccount: vi.fn(),
    myDashboard: vi.fn(),
    // Mocked so the test can assert the dashboard no longer fetches
    // the account-page settings.
    getBranding: vi.fn(),
    listApiKeys: vi.fn(),
    listWebhooks: vi.fn(),
    deleteDocument: vi.fn(),
    logout: vi.fn(),
    startCheckout: vi.fn(),
  };
});

const FREE_ACCOUNT = {
  id: "acc-1",
  email: "owner@example.com",
  tier: "free" as const,
  is_premium: false,
  alerts_enabled: false,
  billing_status: "active" as const,
  email_verified: true,
};

function doc(overrides: Record<string, unknown>) {
  return {
    id: "doc-1",
    title: "Contract",
    status: "pending",
    sender_email: "owner@example.com",
    original_file: "/api/documents/doc-1/files/original/?download_token=tok",
    signed_file: null,
    signing_mode: "parallel" as const,
    photo_required: false,
    signing_url: null,
    created_at: "2026-11-21T13:00:00Z",
    updated_at: "2026-11-21T13:00:00Z",
    ...overrides,
  };
}

const PENDING = doc({
  id: "doc-pending",
  title: "Pending contract",
  signing_url: "https://staging.getsignseen.com/s/token-1",
});
const DRAFT = doc({
  id: "doc-draft",
  title: "Draft contract",
  status: "draft",
});
const SIGNED = doc({
  id: "doc-signed",
  title: "Signed contract",
  status: "signed",
  signed_file: "/api/documents/doc-2/files/signed/?download_token=tok",
});
const EXPIRED = doc({
  id: "doc-expired",
  title: "Expired contract",
  status: "expired",
});

function loadDashboard(
  documents: ReturnType<typeof doc>[],
  premium = false,
  accountOverrides: Partial<typeof FREE_ACCOUNT> = {},
) {
  vi.mocked(getAuthToken).mockReturnValue("token-1");
  vi.mocked(myAccount).mockResolvedValue({
    ...(premium
      ? { ...FREE_ACCOUNT, tier: "premium" as const, is_premium: true }
      : FREE_ACCOUNT),
    ...accountOverrides,
  });
  vi.mocked(myDashboard).mockResolvedValue({
    tier: premium ? "premium" : "free",
    is_premium: premium,
    storage_used_bytes: 0,
    storage_limit_bytes: (premium ? 5 * 1024 : 100) * 1024 * 1024,
    documents,
    signed_documents: [],
  });
  render(<DashboardPage />);
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("DashboardPage top buttons (#417)", () => {
  it("shows Send a Document, Verify a Document, Account, and Log Out", async () => {
    vi.mocked(logout).mockResolvedValue(undefined);
    loadDashboard([PENDING]);

    expect(await screen.findByText("Pending contract")).toBeTruthy();
    expect(
      screen.getByRole("link", { name: "Send a Document" }).getAttribute("href")
    ).toBe("/send");
    expect(
      screen.getByRole("link", { name: "Verify a Document" }).getAttribute("href")
    ).toBe("/verify");
    expect(
      screen.getByRole("link", { name: "Account" }).getAttribute("href")
    ).toBe("/account");

    fireEvent.click(screen.getByRole("button", { name: "Log Out" }));
    await waitFor(() => expect(vi.mocked(logout)).toHaveBeenCalled());
  });

  it("does not render or fetch the account-page settings boxes", async () => {
    loadDashboard([PENDING]);

    expect(await screen.findByText("Pending contract")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Branding" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "API keys" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Webhooks" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Manage billing" })).toBeNull();
    expect(screen.queryByText(/Storage:/)).toBeNull();
    expect(vi.mocked(getBranding)).not.toHaveBeenCalled();
    expect(vi.mocked(listApiKeys)).not.toHaveBeenCalled();
    expect(vi.mocked(listWebhooks)).not.toHaveBeenCalled();
  });
});

describe("DashboardPage document tabs (#104)", () => {
  it("groups documents into In Progress, Draft, Complete, and Expired tabs with counts", async () => {
    loadDashboard([PENDING, DRAFT, SIGNED, EXPIRED]);

    expect(await screen.findByRole("tab", { name: "In Progress (1)" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Draft (1)" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Complete (1)" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Expired (1)" })).toBeTruthy();

    // In Progress is the default tab: only the pending document shows.
    expect(screen.getByText("Pending contract")).toBeTruthy();
    expect(screen.queryByText("Draft contract")).toBeNull();
    expect(screen.queryByText("Signed contract")).toBeNull();

    fireEvent.click(screen.getByRole("tab", { name: "Draft (1)" }));
    expect(screen.getByText("Draft contract")).toBeTruthy();
    expect(screen.queryByText("Pending contract")).toBeNull();

    fireEvent.click(screen.getByRole("tab", { name: "Complete (1)" }));
    expect(screen.getByText("Signed contract")).toBeTruthy();
    expect(screen.queryByText("Expired contract")).toBeNull();
    expect(screen.queryByText("Pending contract")).toBeNull();

    // Expired documents get their own tab (#197): an expired unsigned
    // document is not complete.
    fireEvent.click(screen.getByRole("tab", { name: "Expired (1)" }));
    expect(screen.getByText("Expired contract")).toBeTruthy();
    expect(screen.queryByText("Signed contract")).toBeNull();
  }, 10000);

  it("shows an empty message for a tab with no documents", async () => {
    loadDashboard([PENDING]);

    fireEvent.click(await screen.findByRole("tab", { name: "Draft (0)" }));
    expect(screen.getByText("No drafts.")).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: "Expired (0)" }));
    expect(screen.getByText("No expired documents.")).toBeTruthy();
  });

  it("shows a 'Documents you've sent' header above the tabs (#154)", async () => {
    loadDashboard([PENDING]);

    const header = await screen.findByRole("heading", {
      name: "Documents you've sent",
    });
    expect(header).toBeTruthy();
    const tablist = screen.getByRole("tablist");
    expect(
      header.compareDocumentPosition(tablist) &
        Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
  });
});


describe("DashboardPage row actions (#104)", () => {
  it("downloads the signed copy for signed documents and the original otherwise", async () => {
    loadDashboard([PENDING, SIGNED]);

    const pendingDownload = await screen.findByRole("link", { name: "Download" });
    expect(pendingDownload.getAttribute("href")).toContain(
      "/api/documents/doc-1/files/original/?download_token=tok"
    );

    fireEvent.click(screen.getByRole("tab", { name: "Complete (1)" }));
    const signedDownload = screen.getByRole("link", { name: "Download" });
    expect(signedDownload.getAttribute("href")).toContain("/api/documents/doc-2/files/signed/?download_token=tok");
    expect(signedDownload.getAttribute("download")).toContain("signed");
  });

  it("asks for confirmation before deleting, then removes the row", async () => {
    loadDashboard([PENDING, DRAFT]);
    vi.mocked(deleteDocument).mockResolvedValue(undefined);

    await screen.findByText("Pending contract");
    fireEvent.click(screen.getAllByRole("button", { name: "Delete" })[0]);

    // Nothing deleted yet: the confirm step appears first.
    expect(vi.mocked(deleteDocument)).not.toHaveBeenCalled();
    expect(
      screen.getByText(/Delete this document\? The document and its files/)
    ).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
    await waitFor(() =>
      expect(vi.mocked(deleteDocument)).toHaveBeenCalledWith("doc-pending")
    );
    await waitFor(() =>
      expect(screen.queryByText("Pending contract")).toBeNull()
    );
    // Still on the In Progress tab, now empty.
    expect(screen.getByText("No documents in progress.")).toBeTruthy();
  });

  it("cancelling the delete leaves the document in place", async () => {
    loadDashboard([PENDING]);

    await screen.findByText("Pending contract");
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(vi.mocked(deleteDocument)).not.toHaveBeenCalled();
    expect(screen.getByText("Pending contract")).toBeTruthy();
    expect(screen.queryByText(/Delete this document\?/)).toBeNull();
  });

  it("deletes drafts from the Draft tab the same way", async () => {
    loadDashboard([DRAFT]);
    vi.mocked(deleteDocument).mockResolvedValue(undefined);

    fireEvent.click(await screen.findByRole("tab", { name: "Draft (1)" }));
    expect(screen.getByText("Draft contract")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
    await waitFor(() =>
      expect(vi.mocked(deleteDocument)).toHaveBeenCalledWith("doc-draft")
    );
    await waitFor(() =>
      expect(screen.queryByText("Draft contract")).toBeNull()
    );
    // The last document is gone, so the overall empty state returns.
    expect(screen.getByText(/No documents yet/)).toBeTruthy();
  });
});


describe("DashboardPage upgrade notices (#151)", () => {
  it("the pending-limit notice is a checkout button (annual by default)", async () => {
    vi.mocked(startCheckout).mockResolvedValue(
      "https://checkout.stripe.test/session-1",
    );
    const originalLocation = window.location;
    let navigatedTo = "";
    Object.defineProperty(window, "location", {
      configurable: true,
      value: {
        ...originalLocation,
        set href(url: string) {
          navigatedTo = url;
        },
        get href() {
          return navigatedTo;
        },
      },
    });
    try {
      loadDashboard([PENDING]);
      await waitFor(() =>
        expect(screen.getByText("Pending contract")).toBeTruthy(),
      );

      fireEvent.click(
        screen.getByRole("button", { name: "upgrade to premium" }),
      );
      // Auto-renewal acknowledgment (#432) gates payment.
      expect(
        screen.getByRole("button", { name: "Continue to payment" }),
      ).toHaveProperty("disabled", true);
      fireEvent.click(
        screen.getByRole("checkbox", { name: /I understand Premium/ }),
      );
      fireEvent.click(
        screen.getByRole("button", { name: "Continue to payment" }),
      );
      await waitFor(() =>
        expect(vi.mocked(startCheckout)).toHaveBeenCalledWith("annual", true),
      );
      expect(navigatedTo).toBe("https://checkout.stripe.test/session-1");

    } finally {
      Object.defineProperty(window, "location", {
        configurable: true,
        value: originalLocation,
      });
    }
  });
});


describe("DashboardPage site navigation (#164)", () => {
  it("shows the shared navigation above the documents", async () => {
    loadDashboard([PENDING]);

    expect(await screen.findByText("Pending contract")).toBeTruthy();
    expect(screen.getByRole("link", { name: "SignSeen" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Home" })).toBeNull();
    // The header nav reads "Send a document" and the page's own
    // top button reads "Send a Document"; both point at /send.
    expect(
      screen.getByRole("link", { name: "Send a document" }).getAttribute("href")
    ).toBe("/send");
    expect(
      screen.getByRole("link", { name: "Send a Document" }).getAttribute("href")
    ).toBe("/send");
    // Signed in here (loadDashboard stores a token), so the header
    // shows Dashboard rather than the logged-out links.
    await waitFor(() =>
      expect(screen.getByRole("link", { name: "Dashboard" })).toBeTruthy()
    );
    expect(screen.queryByRole("link", { name: "Log in" })).toBeNull();
  });
});


describe("DashboardPage verify-email hint (#351)", () => {
  it("shows the hint only for an unverified account", async () => {
    loadDashboard([PENDING], false, { email_verified: false });

    expect(
      await screen.findByText(/Verify your email to see documents you have signed/)
    ).toBeTruthy();
  });

  it("hides the hint for a verified account", async () => {
    loadDashboard([PENDING]);

    expect(await screen.findByText("Pending contract")).toBeTruthy();
    expect(
      screen.queryByText(/Verify your email to see documents you have signed/)
    ).toBeNull();
  });
});
