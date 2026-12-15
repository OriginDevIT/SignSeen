// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import SignupPage from "./page";
import { signup, startCheckout } from "../../lib/api";

vi.mock("next/navigation", () => {
  const router = { replace: vi.fn(), push: vi.fn() };
  return { useRouter: () => router };
});

vi.mock("../../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/api")>();
  return {
    ...actual,
    signup: vi.fn(),
    startCheckout: vi.fn(),
  };
});

vi.mock("../../components/GoogleSignIn", () => ({
  default: () => null,
}));

async function fillAndSubmit() {
  fireEvent.change(screen.getByPlaceholderText("Email"), {
    target: { value: "new@example.com" },
  });
  fireEvent.change(
    screen.getByPlaceholderText("Password (10+ characters)"),
    { target: { value: "password-123" } },
  );
  const ack = screen.queryByRole("checkbox", {
    name: /I understand Premium/,
  });
  if (ack) fireEvent.click(ack);
  fireEvent.click(
    screen.getByRole("checkbox", { name: /I agree to the/ }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: /Create account/ }),
  );
}

describe("SignupPage plan choice (#173)", () => {
  let navigatedTo = "";
  let originalLocation: Location;

  beforeEach(() => {
    vi.clearAllMocks();
    navigatedTo = "";
    originalLocation = window.location;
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
    vi.mocked(signup).mockResolvedValue({
      token: "tok-1",
      account: { email: "new@example.com" },
    } as never);
    vi.mocked(startCheckout).mockResolvedValue(
      "https://checkout.stripe.test/session-1",
    );
  });

  afterEach(() => {
    cleanup();
    Object.defineProperty(window, "location", {
      configurable: true,
      value: originalLocation,
    });
  });

  it("Free creates the account and routes to the dashboard without checkout", async () => {
    const { useRouter } = await import("next/navigation");
    render(<SignupPage />);
    fireEvent.click(screen.getByRole("radio", { name: "Free" }));

    await fillAndSubmit();

    await waitFor(() =>
      expect(vi.mocked(signup)).toHaveBeenCalledWith(
        "new@example.com",
        "password-123",
        "",
        true,
      ),
    );
    expect(vi.mocked(startCheckout)).not.toHaveBeenCalled();
    expect(useRouter().push).toHaveBeenCalledWith("/dashboard");
    expect(navigatedTo).toBe("");
  });

  it("Premium annual calls startCheckout('annual') and navigates to Stripe", async () => {
    render(<SignupPage />);
    fireEvent.click(
      screen.getByRole("radio", { name: /Premium - \$50\/year \(16\.67% discount\)/ }),
    );
    expect(
      screen.getByRole("button", {
        name: "Create account and continue to payment",
      }),
    ).toBeTruthy();

    await fillAndSubmit();

    await waitFor(() =>
      expect(vi.mocked(startCheckout)).toHaveBeenCalledWith("annual", true),
    );
    expect(navigatedTo).toBe("https://checkout.stripe.test/session-1");
  });

  it("Premium monthly calls startCheckout('monthly')", async () => {
    render(<SignupPage />);
    fireEvent.click(
      screen.getByRole("radio", { name: /Premium - \$5\/month/ }),
    );

    await fillAndSubmit();

    await waitFor(() =>
      expect(vi.mocked(startCheckout)).toHaveBeenCalledWith("monthly", true),
    );
    expect(navigatedTo).toBe("https://checkout.stripe.test/session-1");
  });

  it("shows short plan labels, annual by default, and comparison boxes", () => {
    render(<SignupPage />);
    expect(screen.getByRole("radio", { name: "Free" })).toBeTruthy();
    expect(
      screen.getByRole("radio", {
        name: "Premium - $50/year (16.67% discount)",
      }),
    ).toHaveProperty("checked", true);
    expect(
      screen.getByRole("radio", { name: "Premium - $5/month" }),
    ).toBeTruthy();
    expect(screen.getByText("1 document pending at a time")).toBeTruthy();
    expect(
      screen.getByText("20 signers per document, sequential or parallel"),
    ).toBeTruthy();
    expect(screen.getByText("No attribution mark")).toBeTruthy();
  });

  it("a failed checkout keeps the free account and shows the error", async () => {
    vi.mocked(startCheckout).mockRejectedValue(new Error("Checkout failed"));
    render(<SignupPage />);
    fireEvent.click(
      screen.getByRole("radio", { name: /Premium - \$50\/year \(16\.67% discount\)/ }),
    );

    await fillAndSubmit();

    await waitFor(() =>
      expect(screen.getByText("Checkout failed")).toBeTruthy(),
    );
    expect(navigatedTo).toBe("");
    expect(
      screen.getByRole("button", {
        name: "Create account and continue to payment",
      }),
    ).toHaveProperty("disabled", false);
  });
});

describe("SignupPage auto-renewal acknowledgment (#432)", () => {
  afterEach(() => cleanup());

  it("premium starts unchecked and blocked; free needs no renewal acknowledgment", () => {
    render(<SignupPage />);
    const renewalBox = screen.getByRole("checkbox", {
      name: /I understand Premium is \$50\/year and renews automatically/,
    });
    const termsBox = screen.getByRole("checkbox", {
      name: /I agree to the/,
    });
    expect(renewalBox).toHaveProperty("checked", false);
    expect(termsBox).toHaveProperty("checked", false);
    const submit = screen.getByRole("button", {
      name: "Create account and continue to payment",
    }) as HTMLButtonElement;
    expect(submit).toHaveProperty("disabled", true);
    // Visibly disabled, not just disabled in code (#454).
    expect(submit.style.opacity).toBe("0.45");
    expect(submit.style.cursor).toBe("not-allowed");
    expect(
      screen.getByText(/Check the auto-renewal box and the Terms/),
    ).toBeTruthy();

    fireEvent.click(termsBox);
    expect(
      screen.getByRole("button", {
        name: "Create account and continue to payment",
      }),
    ).toHaveProperty("disabled", true);

    fireEvent.click(renewalBox);
    expect(submit).toHaveProperty("disabled", false);
    expect(submit.style.opacity).toBe("1");
    expect(submit.style.cursor).toBe("pointer");

    fireEvent.click(screen.getByRole("radio", { name: "Free" }));
    expect(
      screen.queryByRole("checkbox", { name: /I understand Premium/ }),
    ).toBeNull();
    expect(
      screen.getByRole("button", { name: "Create account" }),
    ).toHaveProperty("disabled", false);
  });
});

describe("SignupPage Terms acknowledgment (#439)", () => {
  afterEach(() => cleanup());

  it("starts unchecked, blocks submit, and gates Google until checked", () => {
    render(<SignupPage />);
    const box = screen.getByRole("checkbox", { name: /I agree to the/ });
    expect(box).toHaveProperty("checked", false);
    expect(
      screen.getByRole("button", {
        name: "Create account and continue to payment",
      }),
    ).toHaveProperty("disabled", true);
    expect(
      screen.getByText(/Terms of Service and Privacy Policy box above/),
    ).toBeTruthy();
    expect(screen.getByRole("link", { name: "Terms of Service" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Privacy Policy" })).toBeTruthy();

    fireEvent.click(box);
    expect(box).toHaveProperty("checked", true);
    expect(
      screen.queryByText(/Terms of Service and Privacy Policy box above/),
    ).toBeNull();
    // Premium also requires the auto-renewal acknowledgment.
    expect(
      screen.getByRole("button", {
        name: "Create account and continue to payment",
      }),
    ).toHaveProperty("disabled", true);
    fireEvent.click(
      screen.getByRole("checkbox", { name: /I understand Premium/ }),
    );
    expect(
      screen.getByRole("button", {
        name: "Create account and continue to payment",
      }),
    ).toHaveProperty("disabled", false);
  });
});

describe("SignupPage site navigation (#164)", () => {
  it("shows the shared navigation", () => {
    render(<SignupPage />);
    expect(screen.getByRole("link", { name: "SignSeen" })).toBeTruthy();
    expect(
      screen.getByRole("link", { name: "SignSeen" }).getAttribute("href")
    ).toBe("/");
    expect(screen.queryByRole("link", { name: "Home" })).toBeNull();
    expect(
      screen
        .getByRole("link", { name: "Send a document" })
        .getAttribute("href")
    ).toBe("/send");
    // The header and the page's own "Already have one? Log in" link
    // both read "Log in" and both point at /login.
    const logins = screen.getAllByRole("link", { name: "Log in" });
    expect(logins).toHaveLength(2);
    expect(logins.every((l) => l.getAttribute("href") === "/login")).toBe(
      true
    );
    expect(screen.getByRole("link", { name: "Create account" })).toBeTruthy();
  });
});
