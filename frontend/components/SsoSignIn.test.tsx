// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";

import SsoSignIn from "./SsoSignIn";
import { listSsoProviders } from "../lib/api";

vi.mock("../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/api")>();
  return {
    ...actual,
    listSsoProviders: vi.fn(),
  };
});

const mockedListSsoProviders = vi.mocked(listSsoProviders);

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("SsoSignIn (#263)", () => {
  it("renders a button per configured provider, linking to the backend start URL", async () => {
    mockedListSsoProviders.mockResolvedValue([
      { id: "prov-1", name: "Acme Corp", domain: "acme.example" },
      { id: "prov-2", name: "Other Org", domain: "" },
    ]);
    render(<SsoSignIn />);
    await waitFor(() =>
      expect(
        screen.getByRole("link", { name: "Continue with Acme Corp" })
      ).toBeTruthy()
    );
    expect(
      screen
        .getByRole("link", { name: "Continue with Acme Corp" })
        .getAttribute("href")
    ).toBe("http://localhost:8000/api/auth/sso/login/?provider=prov-1");
    expect(
      screen.getByRole("link", { name: "Continue with Other Org" })
    ).toBeTruthy();
  });

  it("renders nothing when no providers are configured", async () => {
    mockedListSsoProviders.mockResolvedValue([]);
    render(<SsoSignIn />);
    await waitFor(() => expect(mockedListSsoProviders).toHaveBeenCalled());
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("renders nothing when the provider list cannot be fetched", async () => {
    mockedListSsoProviders.mockRejectedValue(new Error("down"));
    render(<SsoSignIn />);
    await waitFor(() => expect(mockedListSsoProviders).toHaveBeenCalled());
    expect(screen.queryByRole("link")).toBeNull();
  });
});
