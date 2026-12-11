// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import SsoCallbackPage from "./page";
import { completeTwoStepLogin, setAuthToken } from "../../../lib/api";

const push = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: vi.fn() }),
}));

vi.mock("../../../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../../lib/api")>();
  return {
    ...actual,
    completeTwoStepLogin: vi.fn(),
    setAuthToken: vi.fn(),
  };
});

const mockedSetAuthToken = vi.mocked(setAuthToken);
const mockedCompleteTwoStepLogin = vi.mocked(completeTwoStepLogin);

function goTo(search: string) {
  window.history.pushState({}, "", `/login/sso${search}`);
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  window.localStorage.clear();
  window.history.pushState({}, "", "/login/sso");
});

describe("SsoCallbackPage (#263)", () => {
  it("stores the session token and goes to the dashboard", async () => {
    goTo("#token=session-token-1");
    render(<SsoCallbackPage />);
    await waitFor(() => expect(mockedSetAuthToken).toHaveBeenCalledWith("session-token-1"));
    expect(push).toHaveBeenCalledWith("/dashboard");
    // The fragment is cleared from history once read (#334).
    expect(window.location.hash).toBe("");
  });

  it("shows the error the backend carried back, with a way back to log in", async () => {
    goTo("#error=sign-in+did+not+complete+-+try+again");
    render(<SsoCallbackPage />);
    await waitFor(() =>
      expect(
        screen.getByText("sign-in did not complete - try again")
      ).toBeTruthy()
    );
    expect(screen.getByRole("link", { name: "Back to log in" })).toBeTruthy();
    expect(mockedSetAuthToken).not.toHaveBeenCalled();
    expect(push).not.toHaveBeenCalled();
  });

  it("shows a generic message when the callback carries nothing usable", async () => {
    goTo("");
    render(<SsoCallbackPage />);
    await waitFor(() =>
      expect(
        screen.getByText(
          "Single sign-on did not complete - try signing in again."
        )
      ).toBeTruthy()
    );
  });

  it("asks for the second factor when the backend returns a challenge token", async () => {
    mockedCompleteTwoStepLogin.mockResolvedValue({
      token: "session-token-2",
      account: {
        id: "acct-1",
        email: "a@example.com",
        name: "",
        tier: "free",
        is_premium: false,
        alerts_enabled: true,
        billing_status: "active",
        two_step_enabled: true,
  email_verified: true,
      },
    });
    goTo("#challenge_token=challenge-1");
    render(<SsoCallbackPage />);
    await waitFor(() =>
      expect(screen.getByPlaceholderText("6-digit code")).toBeTruthy()
    );
    fireEvent.change(screen.getByPlaceholderText("6-digit code"), {
      target: { value: "123456" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Verify and log in" }));
    await waitFor(() =>
      expect(mockedCompleteTwoStepLogin).toHaveBeenCalledWith("challenge-1", {
        code: "123456",
      })
    );
    expect(push).toHaveBeenCalledWith("/dashboard");
  });
});
