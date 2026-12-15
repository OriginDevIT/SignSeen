// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useRouter } from "next/navigation";

import AccountPage from "./page";
import {
  ApiError,
  createApiKey,
  createWebhook,
  deleteWebhook,
  getAuthToken,
  getBranding,
  listApiKeys,
  listWebhookDeliveries,
  listWebhooks,
  myAccount,
  myDashboard,
  revokeApiKey,
  rotateApiKey,
  rotateWebhookSecret,
  startCheckout,
  updateWebhook,
  type ApiKeyInfo,
  type WebhookEndpointInfo,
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
    getBranding: vi.fn(),
    startCheckout: vi.fn(),
    listApiKeys: vi.fn(),
    createApiKey: vi.fn(),
    revokeApiKey: vi.fn(),
    rotateApiKey: vi.fn(),
    listWebhooks: vi.fn(),
    createWebhook: vi.fn(),
    updateWebhook: vi.fn(),
    deleteWebhook: vi.fn(),
    rotateWebhookSecret: vi.fn(),
    listWebhookDeliveries: vi.fn(),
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


function loadAccount(
  premium = false,
  keys: ApiKeyInfo[] = [],
  hooks: WebhookEndpointInfo[] = [],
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
    documents: [],
    signed_documents: [],
  });
  vi.mocked(getBranding).mockRejectedValue(new Error("no branding"));
  vi.mocked(listApiKeys).mockResolvedValue(keys);
  vi.mocked(listWebhooks).mockResolvedValue(hooks);
  render(<AccountPage />);
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("AccountPage moved boxes (#417)", () => {
  it("renders the subscription, branding, API keys, and webhooks boxes", async () => {
    loadAccount();

    expect(await screen.findByRole("heading", { name: "Account" })).toBeTruthy();
    expect(screen.getByText("Free plan")).toBeTruthy();
    expect(screen.getByText(/Storage: 0.0 MB of 100.0 MB/)).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Branding" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "API keys" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Webhooks" })).toBeTruthy();
    expect(screen.getByText("No API keys yet.")).toBeTruthy();
    expect(screen.getByText("No webhook endpoints yet.")).toBeTruthy();
  });

  it("links to Profile and back to the dashboard, with the shared header", async () => {
    loadAccount();

    expect(await screen.findByRole("heading", { name: "Account" })).toBeTruthy();
    expect(
      screen.getByRole("link", { name: "Profile" }).getAttribute("href")
    ).toBe("/profile");
    expect(
      screen.getByRole("link", { name: "Back to Dashboard" }).getAttribute("href")
    ).toBe("/dashboard");
    expect(screen.getByRole("link", { name: "SignSeen" })).toBeTruthy();
  });

  it("shows Manage billing and Pause subscription for premium accounts", async () => {
    loadAccount(true);

    expect(await screen.findByText("Premium plan")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Manage billing" })).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "Pause subscription" })
    ).toBeTruthy();
    // Online cancellation path is stated on the account page (#432).
    expect(screen.getByText(/You can cancel online at any time/)).toBeTruthy();
  });

  it("the branding upgrade notice is a checkout button (annual by default)", async () => {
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
      loadAccount();
      fireEvent.click(await screen.findByRole("button", { name: "upgrade" }));
      fireEvent.click(
        screen.getByRole("checkbox", {
          name: /I understand Premium is \$50\/year/,
        }),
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

describe("AccountPage auth guard (#417)", () => {
  it("redirects to login when there is no token", () => {
    vi.mocked(getAuthToken).mockReturnValue(null);
    render(<AccountPage />);

    expect(useRouter().replace).toHaveBeenCalledWith("/login");
    expect(vi.mocked(myAccount)).not.toHaveBeenCalled();
  });

  it("redirects to login on a 401 from the account load", async () => {
    vi.mocked(getAuthToken).mockReturnValue("token-1");
    vi.mocked(myAccount).mockRejectedValue(new ApiError("unauthorized", 401));
    vi.mocked(myDashboard).mockResolvedValue({
      tier: "free",
      is_premium: false,
      storage_used_bytes: 0,
      storage_limit_bytes: 100 * 1024 * 1024,
      documents: [],
      signed_documents: [],
    });
    vi.mocked(getBranding).mockRejectedValue(new Error("no branding"));
    vi.mocked(listApiKeys).mockResolvedValue([]);
    vi.mocked(listWebhooks).mockResolvedValue([]);
    render(<AccountPage />);

    await waitFor(() =>
      expect(useRouter().replace).toHaveBeenCalledWith("/login")
    );
  });
});

describe("AccountPage signing alerts toggle (#186)", () => {
  it("is disabled for free accounts, since alerts only send for premium", async () => {
    loadAccount();

    const toggle = await screen.findByRole("checkbox", {
      name: /Signing alerts/,
    });
    expect(toggle).toHaveProperty("disabled", true);
  });

  it("is enabled for premium accounts", async () => {
    loadAccount(true);

    const toggle = await screen.findByRole("checkbox", {
      name: /Signing alerts/,
    });
    expect(toggle).toHaveProperty("disabled", false);
  });
});

describe("AccountPage premium buttons (#198)", () => {
  it("the annual button says it saves $10/yr against monthly billing", async () => {
    loadAccount();

    expect(
      await screen.findByRole("button", {
        name: "Premium - $50/yr - Save $10/yr",
      }),
    ).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "Premium - $5/mo" }),
    ).toBeTruthy();
  });

  it("upgrade buttons are visibly disabled until the renewal box is checked (#454)", async () => {
    loadAccount();

    const annual = (await screen.findByRole("button", {
      name: "Premium - $50/yr - Save $10/yr",
    })) as HTMLButtonElement;
    const monthly = screen.getByRole("button", {
      name: "Premium - $5/mo",
    }) as HTMLButtonElement;
    expect(annual).toHaveProperty("disabled", true);
    expect(annual.style.opacity).toBe("0.45");
    expect(annual.style.cursor).toBe("not-allowed");
    expect(monthly.style.opacity).toBe("0.45");

    fireEvent.click(
      screen.getByRole("checkbox", { name: /I understand Premium/ }),
    );
    expect(annual).toHaveProperty("disabled", false);
    expect(annual.style.opacity).toBe("1");
    expect(annual.style.cursor).toBe("pointer");
    expect(monthly.style.opacity).toBe("1");
  });
});

describe("AccountPage branding logo picker (#199)", () => {
  it("renders a styled picker and shows the chosen logo's name (premium)", async () => {
    loadAccount(true);
    const chooseButton = await screen.findByRole("button", {
      name: "Choose logo",
    });
    expect(chooseButton).toBeTruthy();
    expect(chooseButton).toHaveProperty("disabled", false);
    expect(screen.getByText("No file chosen")).toBeTruthy();
    const fileInput = document.querySelector(
      'input[type="file"]',
    ) as HTMLInputElement;
    fireEvent.change(fileInput, {
      target: {
        files: [new File(["png"], "logo.png", { type: "image/png" })],
      },
    });
    expect(screen.getByText("logo.png")).toBeTruthy();
    expect(screen.queryByText("No file chosen")).toBeNull();
  });

  it("disables the logo picker for free accounts", async () => {
    loadAccount();
    const chooseButton = await screen.findByRole("button", {
      name: "Choose logo",
    });
    expect(chooseButton).toHaveProperty("disabled", true);
  });
});

describe("AccountPage API keys (#260)", () => {
  const KEY = {
    id: "key-1",
    name: "CI runner",
    key_prefix: "ss_AbCdEfGhIj",
    last_used_at: null,
    revoked_at: null,
    created_at: "2026-12-10T00:00:00Z",
  };

  it("lists keys with prefix only, and shows the empty state otherwise", async () => {
    loadAccount(false, [KEY]);

    expect(await screen.findByText("CI runner")).toBeTruthy();
    expect(screen.getByText(/ss_AbCdEfGhIj/)).toBeTruthy();
    expect(screen.queryByText(/ss_AbCdEfGhIjKlMn/)).toBeNull();
    expect(screen.getByText("active")).toBeTruthy();
  });

  it("shows the new key once after creation, then hides it on dismiss", async () => {
    vi.mocked(createApiKey).mockResolvedValue({
      ...KEY,
      key: "ss_AbCdEfGhIjKlMnOpQrStUvWxYz",
    });
    loadAccount();

    await screen.findByText("No API keys yet.");
    fireEvent.change(screen.getByLabelText("New API key name"), {
      target: { value: "CI runner" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create key" }));

    await waitFor(() =>
      expect(vi.mocked(createApiKey)).toHaveBeenCalledWith("CI runner")
    );
    expect(
      screen.getByText("Copy this key now - it cannot be shown again.")
    ).toBeTruthy();
    expect(screen.getByText("ss_AbCdEfGhIjKlMnOpQrStUvWxYz")).toBeTruthy();
    expect(screen.getByText("CI runner")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(
      screen.queryByText("ss_AbCdEfGhIjKlMnOpQrStUvWxYz")
    ).toBeNull();
  });

  it("asks for confirmation before revoking, then marks the key revoked", async () => {
    vi.mocked(revokeApiKey).mockResolvedValue({
      ...KEY,
      revoked_at: "2026-12-10T01:00:00Z",
    });
    loadAccount(false, [KEY]);

    await screen.findByText("CI runner");
    fireEvent.click(screen.getByRole("button", { name: "Revoke" }));

    expect(vi.mocked(revokeApiKey)).not.toHaveBeenCalled();
    expect(
      screen.getByText(/Revoke this key\? It stops working immediately/)
    ).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Confirm revoke" }));
    await waitFor(() =>
      expect(vi.mocked(revokeApiKey)).toHaveBeenCalledWith("key-1")
    );
    await waitFor(() => expect(screen.getByText("revoked")).toBeTruthy());
    expect(screen.queryByRole("button", { name: "Revoke" })).toBeNull();
  });

  it("rotates a key and shows the replacement once", async () => {
    const replacement = {
      id: "key-2",
      name: "CI runner",
      key_prefix: "ss_ZyXwVuTsRq",
      key: "ss_ZyXwVuTsRqPoNmLkJiHgFeDcBa",
      last_used_at: null,
      revoked_at: null,
      created_at: "2026-12-10T02:00:00Z",
    };
    vi.mocked(rotateApiKey).mockResolvedValue(replacement);
    loadAccount(false, [KEY]);

    await screen.findByText("CI runner");
    fireEvent.click(screen.getByRole("button", { name: "Rotate" }));

    await waitFor(() =>
      expect(vi.mocked(rotateApiKey)).toHaveBeenCalledWith("key-1")
    );
    expect(
      screen.getByText("Copy this key now - it cannot be shown again.")
    ).toBeTruthy();
    expect(screen.getByText("ss_ZyXwVuTsRqPoNmLkJiHgFeDcBa")).toBeTruthy();
  });
});

describe("AccountPage webhooks (#261)", () => {
  const ENDPOINT: WebhookEndpointInfo = {
    id: "ep-1",
    url: "https://example.com/hooks/signseen",
    events: ["document.sent", "document.signed"],
    secret_prefix: "whsec_AbCdEf",
    is_active: true,
    disabled_at: null,
    consecutive_failures: 0,
    created_at: "2026-12-10T00:00:00Z",
    updated_at: "2026-12-10T00:00:00Z",
  };

  it("lists endpoints with prefix only, and shows the empty state otherwise", async () => {
    loadAccount(false, [], [ENDPOINT]);

    expect(await screen.findByText("https://example.com/hooks/signseen")).toBeTruthy();
    expect(screen.getByText(/whsec_AbCdEf/)).toBeTruthy();
    expect(screen.getByText(/document.sent, document.signed/)).toBeTruthy();
    expect(screen.getByText("active")).toBeTruthy();
  });

  it("shows the empty state when there are no endpoints", async () => {
    loadAccount();

    expect(await screen.findByText("No webhook endpoints yet.")).toBeTruthy();
  });

  it("shows the new signing secret once after creation, then hides it on dismiss", async () => {
    vi.mocked(createWebhook).mockResolvedValue({
      ...ENDPOINT,
      secret: "whsec_AbCdEfGhIjKlMnOpQrStUvWxYz",
    });
    loadAccount();

    await screen.findByText("No webhook endpoints yet.");
    fireEvent.change(screen.getByLabelText("New webhook endpoint URL"), {
      target: { value: "https://example.com/hooks/signseen" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create endpoint" }));

    await waitFor(() =>
      expect(vi.mocked(createWebhook)).toHaveBeenCalledWith(
        "https://example.com/hooks/signseen",
        [
          "document.sent",
          "document.viewed",
          "document.signed",
          "document.completed",
          "document.declined",
          "document.expired",
        ]
      )
    );
    expect(
      screen.getByText("Copy this signing secret now - it cannot be shown again.")
    ).toBeTruthy();
    expect(screen.getByText("whsec_AbCdEfGhIjKlMnOpQrStUvWxYz")).toBeTruthy();
    expect(screen.getByText("https://example.com/hooks/signseen")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(
      screen.queryByText("whsec_AbCdEfGhIjKlMnOpQrStUvWxYz")
    ).toBeNull();
  });

  it("disables and re-enables an endpoint", async () => {
    vi.mocked(updateWebhook).mockResolvedValue({
      ...ENDPOINT,
      is_active: false,
      disabled_at: "2026-12-10T01:00:00Z",
    });
    loadAccount(false, [], [ENDPOINT]);

    await screen.findByText("https://example.com/hooks/signseen");
    fireEvent.click(screen.getByRole("button", { name: "Disable" }));

    await waitFor(() =>
      expect(vi.mocked(updateWebhook)).toHaveBeenCalledWith("ep-1", {
        is_active: false,
      })
    );
    await waitFor(() => expect(screen.getByText("disabled")).toBeTruthy());
  });

  it("rotates a secret and shows the replacement once", async () => {
    vi.mocked(rotateWebhookSecret).mockResolvedValue({
      ...ENDPOINT,
      secret_prefix: "whsec_ZyXwVu",
      secret: "whsec_ZyXwVuTsRqPoNmLkJiHgFeDcBa",
    });
    loadAccount(false, [], [ENDPOINT]);

    await screen.findByText("https://example.com/hooks/signseen");
    fireEvent.click(screen.getByRole("button", { name: "Rotate secret" }));

    await waitFor(() =>
      expect(vi.mocked(rotateWebhookSecret)).toHaveBeenCalledWith("ep-1")
    );
    expect(
      screen.getByText("Copy this signing secret now - it cannot be shown again.")
    ).toBeTruthy();
    expect(screen.getByText("whsec_ZyXwVuTsRqPoNmLkJiHgFeDcBa")).toBeTruthy();
  });

  it("shows the delivery log for an endpoint", async () => {
    vi.mocked(listWebhookDeliveries).mockResolvedValue({
      deliveries: [
        {
          id: "dl-1",
          endpoint_id: "ep-1",
          event_type: "document.sent",
          event_id: "evt-1",
          document_id: "doc-1",
          payload: { type: "document.sent" },
          status: "delivered",
          attempts: 1,
          next_attempt_at: null,
          last_status_code: 200,
          last_error: "",
          delivered_at: "2026-12-10T00:01:00Z",
          created_at: "2026-12-10T00:00:00Z",
        },
      ],
      page: 1,
      page_size: 50,
      total: 1,
    });
    loadAccount(false, [], [ENDPOINT]);

    await screen.findByText("https://example.com/hooks/signseen");
    fireEvent.click(screen.getByRole("button", { name: "Deliveries" }));

    await waitFor(() =>
      expect(vi.mocked(listWebhookDeliveries)).toHaveBeenCalledWith("ep-1")
    );
    expect(screen.getByText("document.sent", { selector: "strong" })).toBeTruthy();
    expect(screen.getByText(/delivered/)).toBeTruthy();
  });

  it("asks for confirmation before deleting, then removes the endpoint", async () => {
    vi.mocked(deleteWebhook).mockResolvedValue(undefined);
    loadAccount(false, [], [ENDPOINT]);

    await screen.findByText("https://example.com/hooks/signseen");
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));

    expect(vi.mocked(deleteWebhook)).not.toHaveBeenCalled();
    expect(
      screen.getByText(/Delete this endpoint\? Its delivery log goes with it./)
    ).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
    await waitFor(() =>
      expect(vi.mocked(deleteWebhook)).toHaveBeenCalledWith("ep-1")
    );
    await waitFor(() =>
      expect(screen.queryByText("https://example.com/hooks/signseen")).toBeNull()
    );
  });
});


