// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

import VerifyEmailPage from "./page";

const verifyEmail = vi.fn();

vi.mock("../../lib/api", () => ({
  verifyEmail: (...args: unknown[]) => verifyEmail(...args),
  getAuthToken: () => null,
}));

afterEach(() => {
  cleanup();
  verifyEmail.mockReset();
  window.history.replaceState(null, "", "/verify-email");
});

describe("VerifyEmailPage (#309)", () => {
  it("verifies from the link parameters and confirms", async () => {
    window.history.replaceState(
      null,
      "",
      "/verify-email?uid=abc&token=xyz"
    );
    verifyEmail.mockResolvedValue(undefined);
    render(<VerifyEmailPage />);
    expect(
      await screen.findByText("Your email address is verified.")
    ).toBeTruthy();
    expect(verifyEmail).toHaveBeenCalledWith("abc", "xyz");
  });

  it("shows the failure for an incomplete link", async () => {
    render(<VerifyEmailPage />);
    expect(
      await screen.findByText("This verification link is incomplete.")
    ).toBeTruthy();
    expect(verifyEmail).not.toHaveBeenCalled();
  });
});
