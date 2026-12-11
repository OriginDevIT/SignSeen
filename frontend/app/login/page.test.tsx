// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import LoginPage from "./page";
import { completeTwoStepLogin, login } from "../../lib/api";

vi.mock("next/navigation", () => {
  const router = { push: vi.fn(), replace: vi.fn() };
  return { useRouter: () => router };
});

vi.mock("../../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/api")>();
  return {
    ...actual,
    login: vi.fn(),
    completeTwoStepLogin: vi.fn(),
    // No SSO providers in the login-page tests: the SSO buttons
    // have their own tests (components/SsoSignIn.test.tsx).
    listSsoProviders: vi.fn().mockResolvedValue([]),
  };
});

const mockedLogin = vi.mocked(login);
const mockedCompleteTwoStepLogin = vi.mocked(completeTwoStepLogin);

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("LoginPage site navigation (#164)", () => {
  it("shows the shared navigation", () => {
    render(<LoginPage />);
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
    expect(screen.getByRole("link", { name: "Log in" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Create account" })).toBeTruthy();
  });
});

describe("LoginPage two-step sign-in (#264)", () => {
  const ACCOUNT = {
    id: "acct-1",
    email: "a@example.com",
    name: "",
    tier: "free" as const,
    is_premium: false,
    alerts_enabled: true,
    billing_status: "active" as const,
    two_step_enabled: true,
  email_verified: true,
  };

  async function submitPassword() {
    render(<LoginPage />);
    fireEvent.change(screen.getByPlaceholderText("Email"), {
      target: { value: "a@example.com" },
    });
    fireEvent.change(screen.getByPlaceholderText("Password"), {
      target: { value: "longpassword1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));
  }

  it("shows the second step when login returns a challenge", async () => {
    mockedLogin.mockResolvedValue({
      two_step_required: true,
      challenge_token: "chal-1",
    });
    await submitPassword();
    await waitFor(() => expect(mockedLogin).toHaveBeenCalledTimes(1));
    expect(
      await screen.findByText(/Two-step authentication is on/)
    ).toBeTruthy();
    expect(screen.getByPlaceholderText("6-digit code")).toBeTruthy();
    expect(screen.queryByPlaceholderText("Password")).toBeNull();
  });

  it("completing the second step logs in and navigates to the dashboard", async () => {
    const { useRouter } = await import("next/navigation");
    mockedLogin.mockResolvedValue({
      two_step_required: true,
      challenge_token: "chal-1",
    });
    mockedCompleteTwoStepLogin.mockResolvedValue({
      token: "tok-2fa",
      account: ACCOUNT,
    });
    await submitPassword();
    fireEvent.change(await screen.findByPlaceholderText("6-digit code"), {
      target: { value: "123456" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Verify and log in" })
    );
    await waitFor(() =>
      expect(mockedCompleteTwoStepLogin).toHaveBeenCalledWith("chal-1", {
        code: "123456",
      })
    );
    expect(useRouter().push).toHaveBeenCalledWith("/dashboard");
  });

  it("a recovery code can be used instead of the authenticator code", async () => {
    mockedLogin.mockResolvedValue({
      two_step_required: true,
      challenge_token: "chal-1",
    });
    mockedCompleteTwoStepLogin.mockResolvedValue({
      token: "tok-2fa",
      account: ACCOUNT,
    });
    await submitPassword();
    fireEvent.click(
      await screen.findByText(/Lost your authenticator\? Use a recovery code/)
    );
    fireEvent.change(screen.getByPlaceholderText("Recovery code"), {
      target: { value: "AAAA-BBBB-CCCC" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Verify and log in" })
    );
    await waitFor(() =>
      expect(mockedCompleteTwoStepLogin).toHaveBeenCalledWith("chal-1", {
        recovery_code: "AAAA-BBBB-CCCC",
      })
    );
  });

  it("a wrong second-step code shows the error and stays on the step", async () => {
    mockedLogin.mockResolvedValue({
      two_step_required: true,
      challenge_token: "chal-1",
    });
    mockedCompleteTwoStepLogin.mockRejectedValue(
      new Error("invalid verification code")
    );
    await submitPassword();
    fireEvent.change(await screen.findByPlaceholderText("6-digit code"), {
      target: { value: "000000" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Verify and log in" })
    );
    expect(
      await screen.findByText("invalid verification code")
    ).toBeTruthy();
    expect(screen.getByPlaceholderText("6-digit code")).toBeTruthy();
  });

  it("a plain login without two-step navigates straight to the dashboard", async () => {
    const { useRouter } = await import("next/navigation");
    mockedLogin.mockResolvedValue({
      token: "tok-plain",
      account: { ...ACCOUNT, two_step_enabled: false },
    });
    await submitPassword();
    await waitFor(() => expect(mockedLogin).toHaveBeenCalledTimes(1));
    expect(useRouter().push).toHaveBeenCalledWith("/dashboard");
    expect(mockedCompleteTwoStepLogin).not.toHaveBeenCalled();
  });
});
