import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  createApiKey,
  createDocumentFromUrl,
  confirmSenderVerification,
  createSession,
  createWebhook,
  deleteWebhook,
  getDocumentReminders,
  listApiKeys,
  listSsoProviders,
  listWebhookDeliveries,
  listWebhooks,
  mediaUrl,
  requestSenderVerification,
  revokeApiKey,
  rotateApiKey,
  rotateWebhookSecret,
  sessionDocumentUrl,
  ssoLoginUrl,
  setRemindersEnabled,
  submitSignature,
  updateWebhook,
  uploadDocument,
  verifyDocument,
  verifyDocumentHash,
} from "./api";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn());
});

describe("uploadDocument", () => {
  it("posts a multipart form to /api/documents/", async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ id: "doc-1" }, 201));
    const file = new File(["%PDF-"], "contract.pdf", {
      type: "application/pdf",
    });
    const result = await uploadDocument(file, "Contract", "s@example.com");
    expect(result.id).toBe("doc-1");

    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/documents/");
    expect(init?.method).toBe("POST");
    const form = init?.body as FormData;
    expect(form).toBeInstanceOf(FormData);
    expect(form.get("title")).toBe("Contract");
    expect(form.get("sender_email")).toBe("s@example.com");
  });

  it("throws an ApiError carrying the server message and status", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ error: "file must be a PDF" }, 400)
    );
    const file = new File(["nope"], "x.txt", { type: "text/plain" });
    await expect(uploadDocument(file, "X", "s@example.com")).rejects.toMatchObject(
      { message: "file must be a PDF", status: 400 }
    );
  });

  it("sends the deadline and reminder switch in the form (#266)", async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ id: "doc-1" }, 201));
    const file = new File(["%PDF-"], "contract.pdf", {
      type: "application/pdf",
    });
    await uploadDocument(
      file,
      "Contract",
      "s@example.com",
      "parallel",
      false,
      [{ name: "", email: "jane@example.com" }],
      "2026-12-20",
      false
    );
    const [, init] = vi.mocked(fetch).mock.calls[0];
    const form = init?.body as FormData;
    expect(form.get("signing_deadline")).toBe("2026-12-20");
    expect(form.get("reminders_enabled")).toBe("false");
  });

  it("omits the deadline and reminder switch when unset (#266)", async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ id: "doc-1" }, 201));
    const file = new File(["%PDF-"], "contract.pdf", {
      type: "application/pdf",
    });
    await uploadDocument(file, "Contract", "s@example.com");
    const [, init] = vi.mocked(fetch).mock.calls[0];
    const form = init?.body as FormData;
    expect(form.get("signing_deadline")).toBeNull();
    expect(form.get("reminders_enabled")).toBeNull();
  });
});

describe("createSession", () => {
  it("posts JSON to the document sessions endpoint", async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ token: "tok" }, 201));
    const result = await createSession("doc-1", "Jane", "j@example.com", true);
    expect(result.token).toBe("tok");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/documents/doc-1/sessions/");
    expect(JSON.parse(init?.body as string)).toMatchObject({
      signer_name: "Jane",
      signer_email: "j@example.com",
      sender_age_representation: true,
    });
  });
});

describe("submitSignature", () => {
  it("posts the ceremony payload to the session sign endpoint", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ status: "signed", chain_valid: true })
    );
    const deviceInfo = {
      userAgent: "ua",
      platform: "p",
      language: "en",
      screenWidth: 1,
      screenHeight: 2,
      timezoneOffsetMinutes: 300,
    };
    const result = await submitSignature("tok123", {
      signature: "data:image/png;base64,AAA",
      photo: "data:image/png;base64,BBB",
      photoConsent: true,
      termsPrivacyAssent: true,
      electronicSigningConsent: true,
      age18Confirmation: true,
      deviceInfo,
    });
    expect(result.status).toBe("signed");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/sessions/tok123/sign/");
    const body = JSON.parse(init?.body as string);
    expect(body.signature).toBe("data:image/png;base64,AAA");
    expect(body.photo).toBe("data:image/png;base64,BBB");
    expect(body.photo_consent).toBe(true);
    expect(body.terms_privacy_assent).toBe(true);
    expect(body.electronic_signing_consent).toBe(true);
    expect(body.age_18_confirmation).toBe(true);
    expect(body.device_info).toEqual(deviceInfo);
  });

  it("sends photo_consent=false when consent is not given", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ status: "signed", chain_valid: true })
    );
    await submitSignature("tok123", {
      signature: "data:image/png;base64,AAA",
      deviceInfo: {
        userAgent: "ua",
        platform: "p",
        language: "en",
        screenWidth: 1,
        screenHeight: 2,
        timezoneOffsetMinutes: 0,
      },
    });
    const [, init] = vi.mocked(fetch).mock.calls[0];
    const body = JSON.parse(init?.body as string);
    expect(body.photo_consent).toBe(false);
    // Affirmations not given are sent as false, never omitted: the
    // server rejects the submit on each one (#429).
    expect(body.terms_privacy_assent).toBe(false);
    expect(body.electronic_signing_consent).toBe(false);
    expect(body.age_18_confirmation).toBe(false);
  });
});

describe("createDocumentFromUrl", () => {
  it("posts the URL payload to /api/documents/from-url/", async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ id: "doc-9" }, 201));
    const result = await createDocumentFromUrl(
      "https://example.com/terms",
      "ToS",
      "s@example.com"
    );
    expect(result.id).toBe("doc-9");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/documents/from-url/");
    expect(JSON.parse(init?.body as string)).toMatchObject({
      url: "https://example.com/terms",
      title: "ToS",
      sender_email: "s@example.com",
    });
  });

  it("sends photo_required in the JSON body", async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ id: "doc-9" }, 201));
    await createDocumentFromUrl(
      "https://example.com/terms",
      "ToS",
      "s@example.com",
      "sequential",
      true
    );
    const [, init] = vi.mocked(fetch).mock.calls[0];
    expect(JSON.parse(init?.body as string)).toMatchObject({
      photo_required: true,
    });
  });

  it("sends the deadline and reminder switch in the JSON body (#266)", async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ id: "doc-9" }, 201));
    await createDocumentFromUrl(
      "https://example.com/terms",
      "ToS",
      "s@example.com",
      "parallel",
      false,
      [{ name: "", email: "jane@example.com" }],
      "2026-12-20",
      false
    );
    const [, init] = vi.mocked(fetch).mock.calls[0];
    expect(JSON.parse(init?.body as string)).toMatchObject({
      signing_deadline: "2026-12-20",
      reminders_enabled: false,
    });
  });
});

describe("document reminders (#266)", () => {
  it("getDocumentReminders fetches the history endpoint", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
        document_id: "doc-1",
        reminders_enabled: true,
        signing_deadline: null,
        reminders: [],
      })
    );
    const result = await getDocumentReminders("doc-1");
    expect(result.reminders).toEqual([]);
    const [url] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/documents/doc-1/reminders/");
  });

  it("setRemindersEnabled posts the switch", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ document_id: "doc-1", reminders_enabled: false })
    );
    const result = await setRemindersEnabled("doc-1", false);
    expect(result.reminders_enabled).toBe(false);
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/documents/doc-1/reminders/");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toMatchObject({
      reminders_enabled: false,
    });
  });
});

describe("sessionDocumentUrl", () => {
  it("builds the token-addressed document URL", () => {
    expect(sessionDocumentUrl("tok123")).toContain(
      "/api/sessions/tok123/document/"
    );
  });
});

describe("mediaUrl", () => {
  it("returns null for null and absolutizes relative paths", () => {
    expect(mediaUrl(null)).toBeNull();
    expect(mediaUrl("/api/documents/doc-1/files/signed/?download_token=tok")).toContain("/api/documents/doc-1/files/signed/?download_token=tok");
  });
});

describe("auth", () => {
  const store: Record<string, string> = {};
  beforeEach(() => {
    for (const k of Object.keys(store)) delete store[k];
    vi.stubGlobal("window", {
      localStorage: {
        getItem: (k: string) => store[k] ?? null,
        setItem: (k: string, v: string) => {
          store[k] = v;
        },
        removeItem: (k: string) => {
          delete store[k];
        },
      },
    });
  });

  it("login posts credentials and stores the token", async () => {
    const { login, getAuthToken, setAuthToken } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
        token: "tok-abc",
        account: { id: "1", email: "a@example.com", tier: "free", is_premium: false },
      })
    );
    setAuthToken(null);
    const result = await login("a@example.com", "longpassword1");
    if (!("account" in result)) {
      throw new Error("expected a session token, got a two-step challenge");
    }
    expect(result.account.email).toBe("a@example.com");
    expect(getAuthToken()).toBe("tok-abc");
    const [, init] = vi.mocked(fetch).mock.calls[0];
    expect(JSON.parse(init?.body as string).email).toBe("a@example.com");
  });

  it("attaches the stored token to later requests", async () => {
    const { setAuthToken, myDashboard } = await import("./api");
    setAuthToken("tok-abc");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ tier: "free", is_premium: false, documents: [] })
    );
    await myDashboard();
    const [, init] = vi.mocked(fetch).mock.calls[0];
    expect(init?.headers.get("Authorization")).toBe("Token tok-abc");
    setAuthToken(null);
  });

  it("logout clears the stored token", async () => {
    const { setAuthToken, getAuthToken, logout } = await import("./api");
    setAuthToken("tok-abc");
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ status: "logged out" }));
    await logout();
    expect(getAuthToken()).toBeNull();
  });

  it("getDocument fetches the public document detail", async () => {
    const { getDocument } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ id: "d1", title: "T", status: "pending" })
    );
    const doc = await getDocument("d1");
    const [url] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/documents/d1/");
    expect(doc.title).toBe("T");
  });

  it("startCheckout returns the Stripe URL", async () => {
    const { startCheckout } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ url: "https://checkout.stripe/x" })
    );
    const url = await startCheckout();
    const [reqUrl, init] = vi.mocked(fetch).mock.calls[0];
    expect(reqUrl).toContain("/api/billing/checkout/");
    expect(init?.method).toBe("POST");
    // Default plan is annual (#52).
    expect(JSON.parse(String(init?.body))).toEqual({
      plan: "annual",
      auto_renewal_acknowledged: false,
    });
    expect(url).toBe("https://checkout.stripe/x");
  });

  it("startCheckout sends a JSON Content-Type on the wire (#51)", async () => {
    const { startCheckout } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ url: "https://checkout.stripe/z" })
    );
    await startCheckout("monthly");
    const [, init] = vi.mocked(fetch).mock.calls[0];
    // Regression: a string body without this header makes fetch send
    // text/plain, and the API answers 415 Unsupported Media Type.
    const headers = new Headers(init?.headers);
    expect(headers.get("Content-Type")).toBe("application/json");
    expect(JSON.parse(String(init?.body))).toEqual({
      plan: "monthly",
      auto_renewal_acknowledged: false,
    });
  });

  it("startCheckout sends the annual plan and acknowledgment on the wire (#432)", async () => {
    const { startCheckout } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ url: "https://checkout.stripe/y" })
    );
    await startCheckout("annual", true);
    const [, init] = vi.mocked(fetch).mock.calls[0];
    expect(JSON.parse(String(init?.body))).toEqual({
      plan: "annual",
      auto_renewal_acknowledged: true,
    });
  });

  it("pauseBilling posts to the pause endpoint", async () => {
    const { pauseBilling } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ billing_status: "paused" })
    );
    const result = await pauseBilling();
    const [reqUrl, init] = vi.mocked(fetch).mock.calls[0];
    expect(reqUrl).toContain("/api/billing/pause/");
    expect(init?.method).toBe("POST");
    expect(result).toBe("paused");
  });
});

describe("stale sender token handling", () => {
  const store: Record<string, string> = {};
  beforeEach(() => {
    for (const k of Object.keys(store)) delete store[k];
    vi.stubGlobal("window", {
      localStorage: {
        getItem: (k: string) => store[k] ?? null,
        setItem: (k: string, v: string) => {
          store[k] = v;
        },
        removeItem: (k: string) => {
          delete store[k];
        },
      },
    });
  });

  it("getSession sends no Authorization header even with a stored token", async () => {
    const { getSession, setAuthToken } = await import("./api");
    setAuthToken("stale-token");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ token: "sess-1", usable: true })
    );
    await getSession("sess-1");
    const [, init] = vi.mocked(fetch).mock.calls[0];
    expect(init?.headers.get("Authorization")).toBeNull();
  });

  it("submitSignature sends no Authorization header", async () => {
    const { submitSignature, setAuthToken } = await import("./api");
    setAuthToken("stale-token");
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ status: "signed" }));
    await submitSignature("sess-1", {
      signature: "data:image/png;base64,AAA",
      deviceInfo: {
        userAgent: "ua",
        platform: "p",
        language: "en",
        screenWidth: 1,
        screenHeight: 2,
        timezoneOffsetMinutes: 0,
      },
    });
    const [, init] = vi.mocked(fetch).mock.calls[0];
    expect(init?.headers.get("Authorization")).toBeNull();
  });

  it("a 401 Invalid token clears the stored token and surfaces detail", async () => {
    const { myDashboard, getAuthToken, setAuthToken } = await import("./api");
    setAuthToken("stale-token");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ detail: "Invalid token." }, 401)
    );
    await expect(myDashboard()).rejects.toMatchObject({
      message: "Invalid token.",
      status: 401,
    });
    expect(getAuthToken()).toBeNull();
  });

  it("a 401 Token expired clears the token and routes to login (#337)", async () => {
    const { myDashboard, getAuthToken, setAuthToken } = await import("./api");
    const assign = vi.fn();
    let stored: string | null = null;
    vi.stubGlobal("window", {
      localStorage: {
        getItem: (k: string) => (k === "signseen_token" ? stored : null),
        setItem: (k: string, v: string) => {
          if (k === "signseen_token") stored = v;
        },
        removeItem: (k: string) => {
          if (k === "signseen_token") stored = null;
        },
      },
      location: { pathname: "/dashboard", assign },
    });
    setAuthToken("expired-token");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ detail: "Token expired - sign in again." }, 401)
    );
    await expect(myDashboard()).rejects.toMatchObject({ status: 401 });
    expect(getAuthToken()).toBeNull();
    expect(assign).toHaveBeenCalledWith("/login");
  });

  it("a credential-check 401 keeps the token and stays put (#337)", async () => {
    const { disableTwoStep, getAuthToken, setAuthToken } = await import(
      "./api"
    );
    const assign = vi.fn();
    let stored: string | null = null;
    vi.stubGlobal("window", {
      localStorage: {
        getItem: (k: string) => (k === "signseen_token" ? stored : null),
        setItem: (k: string, v: string) => {
          if (k === "signseen_token") stored = v;
        },
        removeItem: (k: string) => {
          if (k === "signseen_token") stored = null;
        },
      },
      location: { pathname: "/profile", assign },
    });
    setAuthToken("live-token");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ error: "invalid verification code" }, 401)
    );
    await expect(disableTwoStep({ code: "000000" })).rejects.toMatchObject({
      status: 401,
    });
    expect(getAuthToken()).toBe("live-token");
    expect(assign).not.toHaveBeenCalled();
  });
});

describe("setSignerEmail", () => {
  const store: Record<string, string> = {};
  beforeEach(() => {
    for (const k of Object.keys(store)) delete store[k];
    vi.stubGlobal("window", {
      localStorage: {
        getItem: (k: string) => store[k] ?? null,
        setItem: (k: string, v: string) => {
          store[k] = v;
        },
        removeItem: (k: string) => {
          delete store[k];
        },
      },
    });
  });

  it("posts the exact email body to the signer-email endpoint, with no Authorization header", async () => {
    const { setSignerEmail, setAuthToken } = await import("./api");
    setAuthToken("stale-token");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ status: "ok", signer_email: "jane@example.com" })
    );
    const result = await setSignerEmail("sess-1", "jane@example.com");
    expect(result.signer_email).toBe("jane@example.com");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/sessions/sess-1/signer-email/");
    expect(JSON.parse(init?.body as string)).toEqual({
      email: "jane@example.com",
    });
    expect(init?.headers.get("Authorization")).toBeNull();
  });
});


describe("setAlertsEnabled", () => {
  const store: Record<string, string> = {};
  beforeEach(() => {
    for (const k of Object.keys(store)) delete store[k];
    vi.stubGlobal("window", {
      localStorage: {
        getItem: (k: string) => store[k] ?? null,
        setItem: (k: string, v: string) => {
          store[k] = v;
        },
        removeItem: (k: string) => {
          delete store[k];
        },
      },
    });
  });

  it("PATCHes /api/auth/me/ with the exact alerts_enabled body", async () => {
    const { setAlertsEnabled, setAuthToken } = await import("./api");
    setAuthToken("tok-abc");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
        id: "1",
        email: "a@example.com",
        tier: "premium",
        is_premium: true,
        alerts_enabled: false,
      })
    );
    const account = await setAlertsEnabled(false);
    expect(account.alerts_enabled).toBe(false);
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/auth/me/");
    expect(init?.method).toBe("PATCH");
    expect(JSON.parse(init?.body as string)).toEqual({
      alerts_enabled: false,
    });
    expect(init?.headers.get("Authorization")).toBe("Token tok-abc");
    setAuthToken(null);
  });

  it("PATCHes /api/auth/me/ with the exact name body", async () => {
    const { updateAccountName, setAuthToken } = await import("./api");
    setAuthToken("tok-abc");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
        id: "1",
        email: "a@example.com",
        name: "Ada",
        tier: "free",
        is_premium: false,
        alerts_enabled: true,
      })
    );
    const account = await updateAccountName("Ada");
    expect(account.name).toBe("Ada");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/auth/me/");
    expect(init?.method).toBe("PATCH");
    expect(JSON.parse(init?.body as string)).toEqual({ name: "Ada" });
    setAuthToken(null);
  });

  it("signup sends the name when given and omits it when blank", async () => {
    const { signup, setAuthToken } = await import("./api");
    const payload = {
      token: "tok-new",
      account: {
        id: "1",
        email: "a@example.com",
        name: "Ada",
        tier: "free",
        is_premium: false,
        alerts_enabled: true,
      },
    };
    vi.mocked(fetch).mockResolvedValue(jsonResponse(payload, 201));
    await signup("a@example.com", "longpassword1", " Ada ", true);
    let [, init] = vi.mocked(fetch).mock.calls[0];
    expect(JSON.parse(init?.body as string)).toEqual({
      email: "a@example.com",
      password: "longpassword1",
      name: "Ada",
      terms_privacy_acknowledged: true,
    });
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ ...payload, account: { ...payload.account, name: "" } }, 201)
    );
    await signup("b@example.com", "longpassword1", "   ", true);
    [, init] = vi.mocked(fetch).mock.calls[1];
    expect(JSON.parse(init?.body as string)).toEqual({
      email: "b@example.com",
      password: "longpassword1",
      terms_privacy_acknowledged: true,
    });
    setAuthToken(null);
  });
});
describe("signing_url (owner-only, issue #15)", () => {
  const store: Record<string, string> = {};
  beforeEach(() => {
    for (const k of Object.keys(store)) delete store[k];
    vi.stubGlobal("window", {
      localStorage: {
        getItem: (k: string) => store[k] ?? null,
        setItem: (k: string, v: string) => {
          store[k] = v;
        },
        removeItem: (k: string) => {
          delete store[k];
        },
      },
    });
  });

  it("getDocument sends the stored token and returns signing_url verbatim", async () => {
    const { getDocument, setAuthToken } = await import("./api");
    setAuthToken("owner-token");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
        id: "d1",
        title: "T",
        status: "pending",
        signing_url: "https://staging.getsignseen.com/s/tok-xyz",
      })
    );
    const doc = await getDocument("d1");
    expect(doc.signing_url).toBe("https://staging.getsignseen.com/s/tok-xyz");
    const [, init] = vi.mocked(fetch).mock.calls[0];
    expect(init?.headers.get("Authorization")).toBe("Token owner-token");
    setAuthToken(null);
  });

  it("getDocument leaves signing_url undefined for an anonymous payload", async () => {
    const { getDocument } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ id: "d1", title: "T", status: "pending" })
    );
    const doc = await getDocument("d1");
    expect(doc.signing_url).toBeUndefined();
  });

  it("myDashboard returns each document's signing_url (URL or null)", async () => {
    const { myDashboard, setAuthToken } = await import("./api");
    setAuthToken("owner-token");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
        tier: "free",
        is_premium: false,
        storage_used_bytes: 0,
        storage_limit_bytes: 100,
        documents: [
          { id: "d1", signing_url: "https://staging.getsignseen.com/s/abc" },
          { id: "d2", signing_url: null },
        ],
        signed_documents: [],
      })
    );
    const dash = await myDashboard();
    expect(dash.documents[0].signing_url).toBe(
      "https://staging.getsignseen.com/s/abc"
    );
    expect(dash.documents[1].signing_url).toBeNull();
    setAuthToken(null);
  });
});

describe("updateBranding", () => {
  const store: Record<string, string> = {};
  beforeEach(() => {
    for (const k of Object.keys(store)) delete store[k];
    vi.stubGlobal("window", {
      localStorage: {
        getItem: (k: string) => store[k] ?? null,
        setItem: (k: string, v: string) => {
          store[k] = v;
        },
        removeItem: (k: string) => {
          delete store[k];
        },
      },
    });
  });

  it("PATCHes JSON brand_name/brand_color to /api/auth/branding/ with the auth token", async () => {
    const { updateBranding, setAuthToken } = await import("./api");
    setAuthToken("tok-abc");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ brand_name: "Acme Legal", brand_color: "#123abc", brand_logo: null })
    );
    const result = await updateBranding({
      brandName: "Acme Legal",
      brandColor: "#123abc",
    });
    expect(result.brand_name).toBe("Acme Legal");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/auth/branding/");
    expect(init?.method).toBe("PATCH");
    expect(init?.headers.get("Authorization")).toBe("Token tok-abc");
    expect(JSON.parse(init?.body as string)).toEqual({
      brand_name: "Acme Legal",
      brand_color: "#123abc",
    });
  });

  it("sends multipart form data (with the logo file) when a logo is chosen", async () => {
    const { updateBranding } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
        brand_name: "Acme Legal",
        brand_color: "",
        brand_logo: "/api/auth/branding/acct-1/logo/",
      })
    );
    const logo = new File(["png-bytes"], "logo.png", { type: "image/png" });
    await updateBranding({ brandName: "Acme Legal", logoFile: logo });
    const [, init] = vi.mocked(fetch).mock.calls[0];
    expect(init?.method).toBe("PATCH");
    const form = init?.body as FormData;
    expect(form).toBeInstanceOf(FormData);
    expect(form.get("brand_name")).toBe("Acme Legal");
    expect((form.get("brand_logo") as File).name).toBe("logo.png");
    expect(form.get("brand_color")).toBeNull();
  });
});

describe("loginWithGoogle", () => {
  const store: Record<string, string> = {};
  beforeEach(() => {
    for (const k of Object.keys(store)) delete store[k];
    vi.stubGlobal("window", {
      localStorage: {
        getItem: (k: string) => store[k] ?? null,
        setItem: (k: string, v: string) => {
          store[k] = v;
        },
        removeItem: (k: string) => {
          delete store[k];
        },
      },
    });
  });

  it("posts the exact id_token body, sends no Authorization, and stores the token", async () => {
    const { loginWithGoogle, getAuthToken, setAuthToken } = await import("./api");
    setAuthToken("stale-token");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
        token: "tok-google",
        account: { id: "1", email: "g@example.com", tier: "free", is_premium: false },
      })
    );
    const result = await loginWithGoogle("google-id-token-123");
    if (!("account" in result)) {
      throw new Error("expected a session token, got a two-step challenge");
    }
    expect(result.account.email).toBe("g@example.com");
    expect(getAuthToken()).toBe("tok-google");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/auth/google/");
    expect(JSON.parse(init?.body as string)).toEqual({
      id_token: "google-id-token-123",
    });
    expect(init?.headers.get("Authorization")).toBeNull();
  });
  it("sends the Terms and Privacy acknowledgment when given (#439)", async () => {
    const { loginWithGoogle, setAuthToken } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
        token: "tok-google",
        account: { id: "1", email: "g@example.com", tier: "free", is_premium: false },
      })
    );
    await loginWithGoogle("google-id-token-123", true);
    const [, init] = vi.mocked(fetch).mock.calls[0];
    expect(JSON.parse(init?.body as string)).toEqual({
      id_token: "google-id-token-123",
      terms_privacy_acknowledged: true,
    });
    setAuthToken(null);
  });
});

describe("two-step authentication (#264)", () => {
  const store: Record<string, string> = {};
  beforeEach(() => {
    for (const k of Object.keys(store)) delete store[k];
    vi.stubGlobal("window", {
      localStorage: {
        getItem: (k: string) => store[k] ?? null,
        setItem: (k: string, v: string) => {
          store[k] = v;
        },
        removeItem: (k: string) => {
          delete store[k];
        },
      },
    });
  });

  it("login returns the challenge and stores no token for a two-step account", async () => {
    const { login, getAuthToken, setAuthToken } = await import("./api");
    setAuthToken(null);
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ two_step_required: true, challenge_token: "chal-1" })
    );
    const result = await login("a@example.com", "longpassword1");
    expect(result).toEqual({
      two_step_required: true,
      challenge_token: "chal-1",
    });
    expect(getAuthToken()).toBeNull();
  });

  it("completeTwoStepLogin posts the challenge and code, then stores the token", async () => {
    const { completeTwoStepLogin, getAuthToken, setAuthToken } = await import(
      "./api"
    );
    setAuthToken(null);
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
        token: "tok-2fa",
        account: { id: "1", email: "a@example.com", tier: "free", is_premium: false },
      })
    );
    const result = await completeTwoStepLogin("chal-1", { code: "123456" });
    expect(result.account.email).toBe("a@example.com");
    expect(getAuthToken()).toBe("tok-2fa");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/auth/login/two-step/");
    expect(JSON.parse(init?.body as string)).toEqual({
      challenge_token: "chal-1",
      code: "123456",
    });
    expect(init?.headers.get("Authorization")).toBeNull();
  });

  it("completeTwoStepLogin can present a recovery code instead", async () => {
    const { completeTwoStepLogin } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
        token: "tok-2fa",
        account: { id: "1", email: "a@example.com", tier: "free", is_premium: false },
      })
    );
    await completeTwoStepLogin("chal-1", { recovery_code: "ABCD-EFGH-IJKL" });
    const [, init] = vi.mocked(fetch).mock.calls[0];
    expect(JSON.parse(init?.body as string)).toEqual({
      challenge_token: "chal-1",
      recovery_code: "ABCD-EFGH-IJKL",
    });
  });

  it("setup/confirm/disable/regenerate post to the two-step endpoints", async () => {
    const {
      confirmTwoStepSetup,
      disableTwoStep,
      regenerateRecoveryCodes,
      startTwoStepSetup,
    } = await import("./api");
    vi.mocked(fetch)
      .mockResolvedValueOnce(
        jsonResponse({
          secret: "JBSWY3DPEHPK3PXP",
          otpauth_url: "otpauth://totp/SignSeen:a%40example.com",
        })
      )
      .mockResolvedValueOnce(
        jsonResponse({ recovery_codes: ["AAAA-BBBB-CCCC"] })
      )
      .mockResolvedValueOnce(jsonResponse({}))
      .mockResolvedValueOnce(
        jsonResponse({ recovery_codes: ["DDDD-EEEE-FFFF"] })
      );

    const setup = await startTwoStepSetup();
    expect(setup.secret).toBe("JBSWY3DPEHPK3PXP");
    const confirm = await confirmTwoStepSetup("123456");
    expect(confirm.recovery_codes).toHaveLength(1);
    await disableTwoStep({ recovery_code: "AAAA-BBBB-CCCC" });
    const regen = await regenerateRecoveryCodes("123456");
    expect(regen.recovery_codes).toEqual(["DDDD-EEEE-FFFF"]);

    const calls = vi.mocked(fetch).mock.calls;
    expect(calls[0][0]).toContain("/api/auth/two-step/setup/");
    expect(calls[1][0]).toContain("/api/auth/two-step/confirm/");
    expect(JSON.parse(calls[1][1]?.body as string)).toEqual({
      code: "123456",
    });
    expect(calls[2][0]).toContain("/api/auth/two-step/disable/");
    expect(JSON.parse(calls[2][1]?.body as string)).toEqual({
      recovery_code: "AAAA-BBBB-CCCC",
    });
    expect(calls[3][0]).toContain("/api/auth/two-step/recovery-codes/");
    expect(JSON.parse(calls[3][1]?.body as string)).toEqual({
      code: "123456",
    });
  });
});

describe("multi-signer shapes", () => {
  it("createSession surfaces the session order and waiting flag", async () => {
    const { createSession } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ token: "tok-2", order: 1, waiting: true, usable: false }, 201)
    );
    const sess = await createSession("doc-1", "Second Signer", "");
    expect(sess.order).toBe(1);
    expect(sess.waiting).toBe(true);
    expect(sess.usable).toBe(false);
  });

  it("submitSignature surfaces document_final=false for intermediate signers", async () => {
    const { submitSignature } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ status: "signed", document_final: false })
    );
    const result = await submitSignature("tok123", {
      signature: "data:image/png;base64,AAA",
      deviceInfo: {
        userAgent: "ua",
        platform: "p",
        language: "en",
        screenWidth: 1,
        screenHeight: 2,
        timezoneOffsetMinutes: 0,
      },
    });
    expect(result.status).toBe("signed");
    expect(result.document_final).toBe(false);
  });
});

describe("document fields (#13)", () => {
  it("getDocumentFields fetches the placement list", async () => {
    const { getDocumentFields } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ page_count: 2, fields: [{ id: "f1", type: "text" }] })
    );
    const data = await getDocumentFields("doc-1");
    const [url] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/documents/doc-1/fields/");
    expect(data.page_count).toBe(2);
    expect(data.fields[0].type).toBe("text");
  });

  it("createDocumentField posts the exact placement body", async () => {
    const { createDocumentField } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ id: "f1", type: "signature", page: 1, x: 0.1, y: 0.2 }, 201)
    );
    const field = await createDocumentField("doc-1", {
      session_id: "sess-1",
      type: "signature",
      page: 1,
      x: 0.1,
      y: 0.2,
    });
    expect(field.id).toBe("f1");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/documents/doc-1/fields/");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual({
      session_id: "sess-1",
      type: "signature",
      page: 1,
      x: 0.1,
      y: 0.2,
    });
  });

  it("createDocumentField includes the drawn box size (#78)", async () => {
    const { createDocumentField } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse(
        {
          id: "f1",
          type: "signature",
          page: 1,
          x: 0.1,
          y: 0.2,
          width: 0.3,
          height: 0.15,
        },
        201
      )
    );
    const field = await createDocumentField("doc-1", {
      session_id: "sess-1",
      type: "signature",
      page: 1,
      x: 0.1,
      y: 0.2,
      width: 0.3,
      height: 0.15,
    });
    expect(field.width).toBe(0.3);
    expect(field.height).toBe(0.15);
    const [, init] = vi.mocked(fetch).mock.calls[0];
    expect(JSON.parse(init?.body as string)).toEqual({
      session_id: "sess-1",
      type: "signature",
      page: 1,
      x: 0.1,
      y: 0.2,
      width: 0.3,
      height: 0.15,
    });
  });

  it("deleteDocumentField sends DELETE to the field URL", async () => {
    const { deleteDocumentField } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(new Response(null, { status: 204 }));
    await deleteDocumentField("doc-1", "f1");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/documents/doc-1/fields/f1/");
    expect(init?.method).toBe("DELETE");
  });

  it("sessionPageUrl builds the token-addressed page image URL", async () => {
    const { sessionPageUrl } = await import("./api");
    expect(sessionPageUrl("tok123", 2)).toContain("/api/sessions/tok123/page/2.png");
  });

  it("uploadDocument sends the signing_mode in the form", async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ id: "doc-1" }, 201));
    const file = new File(["%PDF-"], "contract.pdf", { type: "application/pdf" });
    await uploadDocument(file, "Contract", "s@example.com", "parallel");
    const [, init] = vi.mocked(fetch).mock.calls[0];
    const form = init?.body as FormData;
    expect(form.get("signing_mode")).toBe("parallel");
  });

  it("uploadDocument sends photo_required in the form", async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ id: "doc-1" }, 201));
    const file = new File(["%PDF-"], "contract.pdf", { type: "application/pdf" });
    await uploadDocument(file, "Contract", "s@example.com", "sequential", true);
    const [, init] = vi.mocked(fetch).mock.calls[0];
    const form = init?.body as FormData;
    expect(form.get("photo_required")).toBe("true");
  });

  it("uploadDocument defaults photo_required to false", async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ id: "doc-1" }, 201));
    const file = new File(["%PDF-"], "contract.pdf", { type: "application/pdf" });
    await uploadDocument(file, "Contract", "s@example.com");
    const [, init] = vi.mocked(fetch).mock.calls[0];
    const form = init?.body as FormData;
    expect(form.get("photo_required")).toBe("false");
  });

  it("submitSignature sends field_values with the exact wire keys", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ status: "signed", document_final: true })
    );
    await submitSignature("tok123", {
      signature: "data:image/png;base64,AAA",
      deviceInfo: {
        userAgent: "ua",
        platform: "p",
        language: "en",
        screenWidth: 1,
        screenHeight: 2,
        timezoneOffsetMinutes: 0,
      },
      fieldValues: [
        { field_id: "f1", value: "data:image/png;base64,BBB" },
        { field_id: "f2", value: true },
        { field_id: "f3", value: "hello" },
      ],
    });
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/sessions/tok123/sign/");
    const body = JSON.parse(init?.body as string);
    expect(body.field_values).toEqual([
      { field_id: "f1", value: "data:image/png;base64,BBB" },
      { field_id: "f2", value: true },
      { field_id: "f3", value: "hello" },
    ]);
    expect(init?.headers.get("Authorization")).toBeNull();
  });
});

describe("verifyDocument", () => {
  it("posts a multipart form to /api/verify/ with no auth header", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
        valid: true,
        document_title: "Contract",
        signed_at: "2026-11-11T18:02:30Z",
        signer_count: 1,
        signer_email: "jane@example.com",
      }),
    );
    const file = new File(["%PDF-"], "signed.pdf", {
      type: "application/pdf",
    });
    const result = await verifyDocument(file);
    expect(result.valid).toBe(true);
    expect(result.document_title).toBe("Contract");

    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/verify/");
    expect(init?.method).toBe("POST");
    const form = init?.body as FormData;
    expect(form).toBeInstanceOf(FormData);
    expect(form.get("file")).toBe(file);
    // req() always passes a real Headers instance; the RequestInit
    // type is wider, so narrow it for the assertion.
    const headers = init?.headers as Headers | undefined;
    expect(headers?.get("Authorization")).toBeNull();
  });

  it("returns the invalid verdict with its reason category", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ valid: false, reason: "seal_mismatch" }),
    );
    const file = new File(["%PDF-"], "signed.pdf", {
      type: "application/pdf",
    });
    const result = await verifyDocument(file);
    expect(result).toEqual({ valid: false, reason: "seal_mismatch" });
  });

  it("throws an ApiError carrying the server message and status", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ error: "file exceeds the 15 MB limit" }, 400),
    );
    const file = new File(["%PDF-"], "big.pdf", {
      type: "application/pdf",
    });
    await expect(verifyDocument(file)).rejects.toMatchObject({
      message: "file exceeds the 15 MB limit",
      status: 400,
    });
  });

  it("throws an ApiError on rate limiting", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse(
        { error: "You can only validate one document per minute." },
        429,
      ),
    );
    const file = new File(["%PDF-"], "signed.pdf", {
      type: "application/pdf",
    });
    await expect(verifyDocument(file)).rejects.toMatchObject({
      status: 429,
    });
  });
});

describe("verifyDocumentHash", () => {
  const claim = {
    sections: [
      {
        document_id: "11111111-1111-1111-1111-111111111111",
        session_id: "22222222-2222-2222-2222-222222222222",
        audit_seal: "a".repeat(64),
        page: 1,
      },
    ],
    file_sha256: "b".repeat(64),
    total_pages: 2,
  };

  it("posts the claim as JSON to /api/verify/hash/ with no auth header", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
        valid: true,
        document_title: "Contract",
        signed_at: "2026-11-11T18:02:30Z",
        signer_count: 1,
      }),
    );
    const result = await verifyDocumentHash(claim);
    expect(result.valid).toBe(true);
    expect(result.signer_count).toBe(1);

    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/verify/hash/");
    expect(init?.method).toBe("POST");
    // req() always passes a real Headers instance; the RequestInit
    // type is wider, so narrow it for the assertion.
    const headers = init?.headers as Headers | undefined;
    expect(headers?.get("Content-Type")).toBe("application/json");
    expect(JSON.parse(init?.body as string)).toEqual(claim);
    expect(headers?.get("Authorization")).toBeNull();
  });

  it("throws an ApiError carrying the server message and status", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ error: "sections must be a non-empty list" }, 400),
    );
    await expect(
      verifyDocumentHash({ ...claim, sections: [] }),
    ).rejects.toMatchObject({
      message: "sections must be a non-empty list",
      status: 400,
    });
  });
});

describe("send flow drafts (#89)", () => {
  it("uploadDocument sends the signer list as a JSON string", async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ id: "doc-1" }, 201));
    const file = new File(["%PDF-"], "contract.pdf", {
      type: "application/pdf",
    });
    await uploadDocument(file, "Contract", "s@example.com", "parallel", false, [
      { name: "Jane", email: "jane@example.com" },
    ]);
    const [, init] = vi.mocked(fetch).mock.calls[0];
    const form = init?.body as FormData;
    expect(form.get("signers")).toBe(
      JSON.stringify([{ name: "Jane", email: "jane@example.com" }])
    );
    expect(form.get("signing_mode")).toBe("parallel");
  });

  it("createDocumentFromUrl sends the signer list in the JSON body", async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ id: "doc-9" }, 201));
    await createDocumentFromUrl(
      "https://example.com/terms",
      "ToS",
      "s@example.com",
      "parallel",
      false,
      [{ name: "", email: "jane@example.com" }]
    );
    const [, init] = vi.mocked(fetch).mock.calls[0];
    expect(JSON.parse(init?.body as string)).toMatchObject({
      signers: [{ name: "", email: "jane@example.com" }],
    });
  });

  it("sendDocument posts to the send endpoint with the draft token", async () => {
    const { sendDocument } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ document: { id: "doc-1", status: "pending" }, sessions: [] })
    );
    const result = await sendDocument("doc-1", "tok-1", true);
    expect(result.document.status).toBe("pending");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/documents/doc-1/send/");
    expect(init?.method).toBe("POST");
    expect((init?.headers as Headers).get("X-Draft-Token")).toBe("tok-1");
    expect(JSON.parse(init?.body as string)).toEqual({
      sender_age_representation: true,
    });
  });

  it("patchDocument patches the draft with the draft token", async () => {
    const { patchDocument } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ id: "doc-1", title: "New" }));
    const doc = await patchDocument(
      "doc-1",
      { title: "New", signers: [{ name: "", email: "jane@example.com" }] },
      "tok-1"
    );
    expect(doc.title).toBe("New");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/documents/doc-1/");
    expect(init?.method).toBe("PATCH");
    expect((init?.headers as Headers).get("X-Draft-Token")).toBe("tok-1");
    expect(JSON.parse(init?.body as string)).toMatchObject({
      title: "New",
      signers: [{ name: "", email: "jane@example.com" }],
    });
  });

  it("discardDraft sends DELETE with the draft token", async () => {
    const { discardDraft } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(new Response(null, { status: 204 }));
    await discardDraft("doc-1", "tok-1");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/documents/doc-1/");
    expect(init?.method).toBe("DELETE");
    expect((init?.headers as Headers).get("X-Draft-Token")).toBe("tok-1");
  });

  it("createDocumentField posts a signer slot for drafts", async () => {
    const { createDocumentField } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ id: "f1", type: "signature", page: 1, x: 0.1, y: 0.2 }, 201)
    );
    const field = await createDocumentField(
      "doc-1",
      { signer_index: 1, type: "signature", page: 1, x: 0.1, y: 0.2 },
      "tok-1"
    );
    expect(field.id).toBe("f1");
    const [, init] = vi.mocked(fetch).mock.calls[0];
    expect(JSON.parse(init?.body as string)).toEqual({
      signer_index: 1,
      type: "signature",
      page: 1,
      x: 0.1,
      y: 0.2,
    });
    expect((init?.headers as Headers).get("X-Draft-Token")).toBe("tok-1");
  });

  it("getDocumentFields sends the draft token when given", async () => {
    const { getDocumentFields } = await import("./api");
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ page_count: 1, fields: [] })
    );
    await getDocumentFields("doc-1", "tok-1");
    const [, init] = vi.mocked(fetch).mock.calls[0];
    expect((init?.headers as Headers).get("X-Draft-Token")).toBe("tok-1");
  });
});

describe("API keys", () => {
  it("listApiKeys GETs /api/auth/api-keys/", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse([
        {
          id: "key-1",
          name: "CI runner",
          key_prefix: "ss_AbCdEfGhIj",
          last_used_at: null,
          revoked_at: null,
          created_at: "2026-12-10T00:00:00Z",
        },
      ])
    );
    const keys = await listApiKeys();
    expect(keys).toHaveLength(1);
    expect(keys[0].key_prefix).toBe("ss_AbCdEfGhIj");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/auth/api-keys/");
    expect(init?.method).toBeUndefined();
  });

  it("createApiKey POSTs the name as JSON", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse(
        {
          id: "key-1",
          name: "CI runner",
          key_prefix: "ss_AbCdEfGhIj",
          key: "ss_AbCdEfGhIjKlMnOpQrStUvWxYz",
          last_used_at: null,
          revoked_at: null,
          created_at: "2026-12-10T00:00:00Z",
        },
        201
      )
    );
    const created = await createApiKey("CI runner");
    expect(created.key).toBe("ss_AbCdEfGhIjKlMnOpQrStUvWxYz");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/auth/api-keys/");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual({ name: "CI runner" });
  });

  it("revokeApiKey POSTs to the revoke endpoint", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
        id: "key-1",
        name: "CI runner",
        key_prefix: "ss_AbCdEfGhIj",
        last_used_at: null,
        revoked_at: "2026-12-10T01:00:00Z",
        created_at: "2026-12-10T00:00:00Z",
      })
    );
    const revoked = await revokeApiKey("key-1");
    expect(revoked.revoked_at).toBe("2026-12-10T01:00:00Z");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/auth/api-keys/key-1/revoke/");
    expect(init?.method).toBe("POST");
  });

  it("rotateApiKey POSTs to the rotate endpoint and returns the new key once", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse(
        {
          id: "key-2",
          name: "CI runner",
          key_prefix: "ss_ZyXwVuTsRq",
          key: "ss_ZyXwVuTsRqPoNmLkJiHgFeDcBa",
          last_used_at: null,
          revoked_at: null,
          created_at: "2026-12-10T02:00:00Z",
        },
        201
      )
    );
    const rotated = await rotateApiKey("key-1");
    expect(rotated.key).toBe("ss_ZyXwVuTsRqPoNmLkJiHgFeDcBa");
    expect(rotated.id).toBe("key-2");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/auth/api-keys/key-1/rotate/");
    expect(init?.method).toBe("POST");
  });
});

describe("Webhooks", () => {
  const endpoint = {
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

  it("listWebhooks GETs /api/auth/webhooks/", async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse([endpoint]));
    const endpoints = await listWebhooks();
    expect(endpoints).toHaveLength(1);
    expect(endpoints[0].url).toBe("https://example.com/hooks/signseen");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/auth/webhooks/");
    expect(init?.method).toBeUndefined();
  });

  it("createWebhook POSTs the URL and events as JSON", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse(
        { ...endpoint, secret: "whsec_AbCdEfGhIjKlMnOpQrStUvWxYz" },
        201
      )
    );
    const created = await createWebhook("https://example.com/hooks/signseen", [
      "document.sent",
      "document.signed",
    ]);
    expect(created.secret).toBe("whsec_AbCdEfGhIjKlMnOpQrStUvWxYz");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/auth/webhooks/");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual({
      url: "https://example.com/hooks/signseen",
      events: ["document.sent", "document.signed"],
    });
  });

  it("updateWebhook PATCHes only the given fields", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ ...endpoint, is_active: false })
    );
    const updated = await updateWebhook("ep-1", { is_active: false });
    expect(updated.is_active).toBe(false);
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/auth/webhooks/ep-1/");
    expect(init?.method).toBe("PATCH");
    expect(JSON.parse(init?.body as string)).toEqual({ is_active: false });
  });

  it("deleteWebhook DELETEs the endpoint", async () => {
    vi.mocked(fetch).mockResolvedValue(
      new Response(null, { status: 204 })
    );
    await deleteWebhook("ep-1");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/auth/webhooks/ep-1/");
    expect(init?.method).toBe("DELETE");
  });

  it("rotateWebhookSecret POSTs to the rotate endpoint and returns the new secret once", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
        ...endpoint,
        secret_prefix: "whsec_ZyXwVu",
        secret: "whsec_ZyXwVuTsRqPoNmLkJiHgFeDcBa",
      })
    );
    const rotated = await rotateWebhookSecret("ep-1");
    expect(rotated.secret).toBe("whsec_ZyXwVuTsRqPoNmLkJiHgFeDcBa");
    expect(rotated.secret_prefix).toBe("whsec_ZyXwVu");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/auth/webhooks/ep-1/rotate/");
    expect(init?.method).toBe("POST");
  });

  it("listWebhookDeliveries GETs the endpoint delivery log", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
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
      })
    );
    const log = await listWebhookDeliveries("ep-1");
    expect(log.total).toBe(1);
    expect(log.deliveries[0].status).toBe("delivered");
    const [url] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/auth/webhooks/ep-1/deliveries/");
  });
});

describe("listSsoProviders (#263)", () => {
  it("fetches the active providers without auth", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse([
        { id: "prov-1", name: "Acme Corp", domain: "acme.example" },
      ])
    );
    const providers = await listSsoProviders();
    expect(providers).toEqual([
      { id: "prov-1", name: "Acme Corp", domain: "acme.example" },
    ]);
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/auth/sso/providers/");
    expect(init?.method).toBe("GET");
    expect(new Headers(init?.headers).get("Authorization")).toBeNull();
  });
});

describe("ssoLoginUrl (#263)", () => {
  it("builds the backend authorization-start URL for a provider", () => {
    expect(ssoLoginUrl("prov-1")).toBe(
      "http://localhost:8000/api/auth/sso/login/?provider=prov-1"
    );
  });
});

describe("sender verification (#370)", () => {
  it("requests a code with the draft token header", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ status: "confirmation code sent" })
    );
    await requestSenderVerification("doc-1", "draft-tok");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/documents/doc-1/sender-verification/");
    expect(init?.method).toBe("POST");
    expect(new Headers(init?.headers).get("X-Draft-Token")).toBe(
      "draft-tok"
    );
  });

  it("confirms with the exact code wire key", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ status: "sender email verified" })
    );
    await confirmSenderVerification("doc-1", "123456", "draft-tok");
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain(
      "/api/documents/doc-1/sender-verification/confirm/"
    );
    expect(JSON.parse(init?.body as string)).toEqual({ code: "123456" });
    expect(new Headers(init?.headers).get("X-Draft-Token")).toBe(
      "draft-tok"
    );
  });
});
