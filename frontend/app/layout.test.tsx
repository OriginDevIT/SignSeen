// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

import RootLayout from "./layout";

afterEach(() => {
  cleanup();
});

describe("Site footer (#277)", () => {
  it("links to the AI info page", () => {
    render(
      <RootLayout>
        <p>child</p>
      </RootLayout>
    );
    expect(
      screen.getByRole("link", { name: "AI info" }).getAttribute("href")
    ).toBe("/ai-info");
    expect(
      screen.getByRole("link", { name: "Support" }).getAttribute("href")
    ).toBe("/support");
    expect(
      screen.getByRole("link", { name: "Terms" }).getAttribute("href")
    ).toBe("/terms");
    expect(
      screen.getByRole("link", { name: "Privacy" }).getAttribute("href")
    ).toBe("/privacy");
  });
});
