// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import ProfilePage from "./page";
import {
  confirmTwoStepSetup,
  deleteAccount,
  disableTwoStep,
  myAccount,
  regenerateRecoveryCodes,
  startTwoStepSetup,
  updateAccountName,
  type AccountInfo,
} from "../../lib/api";

vi.mock("next/navigation", () => {
  const router = { push: vi.fn(), replace: vi.fn() };
  return { useRouter: () => router };
});

vi.mock("../../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/api")>();
  return {
    ...actual,
    myAccount: vi.fn(),
    updateAccountName: vi.fn(),
    deleteAccount: vi.fn(),
    startTwoStepSetup: vi.fn(),
    confirmTwoStepSetup: vi.fn(),
    disableTwoStep: vi.fn(),
    regenerateRecoveryCodes: vi.fn(),
  };
});

const mockedMyAccount = vi.mocked(myAccount);
const mockedUpdateAccountName = vi.mocked(updateAccountName);
const mockedDeleteAccount = vi.mocked(deleteAccount);
const mockedStartTwoStepSetup = vi.mocked(startTwoStepSetup);
const mockedConfirmTwoStepSetup = vi.mocked(confirmTwoStepSetup);
const mockedDisableTwoStep = vi.mocked(disableTwoStep);
const mockedRegenerateRecoveryCodes = vi.mocked(regenerateRecoveryCodes);

const ACCOUNT: AccountInfo = {
  id: "acct-1",
  email: "sender@example.com",
  name: "Sender Person",
  tier: "free",
  is_premium: false,
  alerts_enabled: true,
  billing_status: "active",
  two_step_enabled: false,
  email_verified: true,
};

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("ProfilePage", () => {
  it("shows the account email and current name", async () => {
    mockedMyAccount.mockResolvedValue(ACCOUNT);
    render(<ProfilePage />);
    expect(await screen.findByText("sender@example.com")).toBeTruthy();
    const input = screen.getByLabelText("Name") as HTMLInputElement;
    expect(input.value).toBe("Sender Person");
  });

  it("saves an edited name and shows confirmation", async () => {
    mockedMyAccount.mockResolvedValue(ACCOUNT);
    mockedUpdateAccountName.mockResolvedValue({ ...ACCOUNT, name: "New Name" });
    render(<ProfilePage />);
    const input = (await screen.findByLabelText("Name")) as HTMLInputElement;
    fireEvent.change(input, { target: { value: "New Name" } });
    fireEvent.click(screen.getByText("Save name"));
    await waitFor(() =>
      expect(mockedUpdateAccountName).toHaveBeenCalledWith("New Name")
    );
    expect(await screen.findByText("Name saved.")).toBeTruthy();
    expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe(
      "New Name"
    );
  });

  it("asks the visitor to log in when there is no account", async () => {
    mockedMyAccount.mockRejectedValue(new Error("unauthorized"));
    render(<ProfilePage />);
    expect(await screen.findByText(/Log in to view your account/)).toBeTruthy();
    // The header nav and the page's own error-state link both read
    // "Log in" and both point at /login.
    const logins = screen.getAllByText("Log in");
    expect(logins).toHaveLength(2);
  });
});

describe("ProfilePage site navigation (#164)", () => {
  it("shows the shared navigation and keeps the Back to dashboard link", async () => {
    mockedMyAccount.mockResolvedValue(ACCOUNT);
    render(<ProfilePage />);
    expect(await screen.findByText("sender@example.com")).toBeTruthy();

    expect(screen.getByRole("link", { name: "SignSeen" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Home" })).toBeNull();
    expect(
      screen
        .getByRole("link", { name: "Send a document" })
        .getAttribute("href")
    ).toBe("/send");
    expect(screen.getByRole("link", { name: "Log in" })).toBeTruthy();
    expect(
      screen.getByRole("link", { name: "Back to dashboard" })
    ).toBeTruthy();
    expect(
      screen
        .getByRole("link", { name: "Back to dashboard" })
        .getAttribute("href")
    ).toBe("/dashboard");
  });
});

describe("ProfilePage close account (#183)", () => {
  it("asks for confirmation before closing, and Cancel backs out", async () => {
    mockedMyAccount.mockResolvedValue(ACCOUNT);
    render(<ProfilePage />);
    expect(await screen.findByText("sender@example.com")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Close account" }));
    expect(screen.getByText(/Close your account?/)).toBeTruthy();
    expect(mockedDeleteAccount).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByText(/Close your account?/)).toBeNull();
    expect(mockedDeleteAccount).not.toHaveBeenCalled();
  });

  it("confirming closes the account and navigates home", async () => {
    const { useRouter } = await import("next/navigation");
    mockedMyAccount.mockResolvedValue(ACCOUNT);
    mockedDeleteAccount.mockResolvedValue(undefined);
    render(<ProfilePage />);
    expect(await screen.findByText("sender@example.com")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Close account" }));
    fireEvent.click(
      screen.getByRole("button", { name: "Confirm close account" })
    );
    await waitFor(() =>
      expect(mockedDeleteAccount).toHaveBeenCalledTimes(1)
    );
    expect(useRouter().push).toHaveBeenCalledWith("/");
  });

  it("a failed close shows the error and stays on the page", async () => {
    mockedMyAccount.mockResolvedValue(ACCOUNT);
    mockedDeleteAccount.mockRejectedValue(
      new Error("Could not close your account")
    );
    render(<ProfilePage />);
    expect(await screen.findByText("sender@example.com")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Close account" }));
    fireEvent.click(
      screen.getByRole("button", { name: "Confirm close account" })
    );
    expect(
      await screen.findByText("Could not close your account")
    ).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "Confirm close account" })
    ).toBeTruthy();
  });
});

describe("ProfilePage two-step authentication (#264)", () => {
  const CODES = ["AAAA-BBBB-CCCC", "DDDD-EEEE-FFFF"];

  it("offers setup when two-step is off, and shows the QR and secret", async () => {
    mockedMyAccount.mockResolvedValue(ACCOUNT);
    mockedStartTwoStepSetup.mockResolvedValue({
      secret: "JBSWY3DPEHPK3PXP",
      otpauth_url: "otpauth://totp/SignSeen:sender%40example.com",
    });
    render(<ProfilePage />);
    expect(await screen.findByText("sender@example.com")).toBeTruthy();
    expect(
      screen.getByText("Two-step authentication")
    ).toBeTruthy();

    fireEvent.click(
      screen.getByRole("button", { name: "Set up two-step authentication" })
    );
    await waitFor(() =>
      expect(mockedStartTwoStepSetup).toHaveBeenCalledTimes(1)
    );
    expect(await screen.findByText(/JBSWY3DPEHPK3PXP/)).toBeTruthy();
    expect(
      screen.getByLabelText("Code from your authenticator app")
    ).toBeTruthy();
  });

  it("confirming setup shows the recovery codes once", async () => {
    mockedMyAccount.mockResolvedValue(ACCOUNT);
    mockedStartTwoStepSetup.mockResolvedValue({
      secret: "JBSWY3DPEHPK3PXP",
      otpauth_url: "otpauth://totp/SignSeen:sender%40example.com",
    });
    mockedConfirmTwoStepSetup.mockResolvedValue({ recovery_codes: CODES });
    render(<ProfilePage />);
    expect(await screen.findByText("sender@example.com")).toBeTruthy();

    fireEvent.click(
      screen.getByRole("button", { name: "Set up two-step authentication" })
    );
    fireEvent.change(
      await screen.findByLabelText("Code from your authenticator app"),
      { target: { value: "123456" } }
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Confirm and enable" })
    );
    await waitFor(() =>
      expect(mockedConfirmTwoStepSetup).toHaveBeenCalledWith("123456")
    );
    expect(await screen.findByText("AAAA-BBBB-CCCC")).toBeTruthy();
    expect(screen.getByText("DDDD-EEEE-FFFF")).toBeTruthy();
    expect(
      screen.getByText(/never shown again/)
    ).toBeTruthy();
  });

  it("a wrong confirmation code shows the error and keeps setup open", async () => {
    mockedMyAccount.mockResolvedValue(ACCOUNT);
    mockedStartTwoStepSetup.mockResolvedValue({
      secret: "JBSWY3DPEHPK3PXP",
      otpauth_url: "otpauth://totp/SignSeen:sender%40example.com",
    });
    mockedConfirmTwoStepSetup.mockRejectedValue(
      new Error("invalid verification code")
    );
    render(<ProfilePage />);
    expect(await screen.findByText("sender@example.com")).toBeTruthy();

    fireEvent.click(
      screen.getByRole("button", { name: "Set up two-step authentication" })
    );
    fireEvent.change(
      await screen.findByLabelText("Code from your authenticator app"),
      { target: { value: "000000" } }
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Confirm and enable" })
    );
    expect(
      await screen.findByText("invalid verification code")
    ).toBeTruthy();
    expect(
      screen.getByLabelText("Code from your authenticator app")
    ).toBeTruthy();
  });

  it("shows the enabled state and disables with a code", async () => {
    mockedMyAccount.mockResolvedValue({ ...ACCOUNT, two_step_enabled: true });
    mockedDisableTwoStep.mockResolvedValue(undefined);
    render(<ProfilePage />);
    expect(await screen.findByText("sender@example.com")).toBeTruthy();
    expect(screen.getByText(/On - signing in asks for a code/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Disable two-step" }));
    fireEvent.change(screen.getByLabelText("Authenticator code"), {
      target: { value: "123456" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Confirm disable two-step" })
    );
    await waitFor(() =>
      expect(mockedDisableTwoStep).toHaveBeenCalledWith({ code: "123456" })
    );
    expect(
      await screen.findByRole("button", {
        name: "Set up two-step authentication",
      })
    ).toBeTruthy();
  });

  it("disabling can use a recovery code instead", async () => {
    mockedMyAccount.mockResolvedValue({ ...ACCOUNT, two_step_enabled: true });
    mockedDisableTwoStep.mockResolvedValue(undefined);
    render(<ProfilePage />);
    expect(await screen.findByText("sender@example.com")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Disable two-step" }));
    fireEvent.click(
      screen.getByText(/Lost your authenticator\? Use a recovery code/)
    );
    fireEvent.change(screen.getByLabelText("Recovery code"), {
      target: { value: "AAAA-BBBB-CCCC" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Confirm disable two-step" })
    );
    await waitFor(() =>
      expect(mockedDisableTwoStep).toHaveBeenCalledWith({
        recovery_code: "AAAA-BBBB-CCCC",
      })
    );
  });

  it("regenerating recovery codes shows the fresh set", async () => {
    mockedMyAccount.mockResolvedValue({ ...ACCOUNT, two_step_enabled: true });
    mockedRegenerateRecoveryCodes.mockResolvedValue({
      recovery_codes: CODES,
    });
    render(<ProfilePage />);
    expect(await screen.findByText("sender@example.com")).toBeTruthy();

    fireEvent.click(
      screen.getByRole("button", { name: "Generate new recovery codes" })
    );
    fireEvent.change(await screen.findByLabelText("Authenticator code"), {
      target: { value: "123456" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Generate new recovery codes" })
    );
    await waitFor(() =>
      expect(mockedRegenerateRecoveryCodes).toHaveBeenCalledWith("123456")
    );
    expect(await screen.findByText("AAAA-BBBB-CCCC")).toBeTruthy();
  });
});
