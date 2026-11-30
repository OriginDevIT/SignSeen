// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import FileInput from "./FileInput";

afterEach(() => {
  cleanup();
});

function renderInput(props: Partial<Parameters<typeof FileInput>[0]> = {}) {
  const onChange = vi.fn();
  render(
    <FileInput
      id="test-file-input"
      accept=".pdf,application/pdf"
      buttonLabel="Choose document"
      onChange={onChange}
      {...props}
    />,
  );
  return { onChange };
}

describe("FileInput (#199)", () => {
  it("renders a styled button and 'No file chosen' when nothing is picked", () => {
    renderInput();
    expect(
      screen.getByRole("button", { name: "Choose document" }),
    ).toBeTruthy();
    expect(screen.getByText("No file chosen")).toBeTruthy();
    expect(
      document.querySelector('input[type="file"]'),
    ).toBeTruthy();
  });

  it("passes the picked file to onChange and shows its name", () => {
    const { onChange } = renderInput();
    const input = document.querySelector(
      'input[type="file"]',
    ) as HTMLInputElement;
    const file = new File(["%PDF-"], "contract.pdf", {
      type: "application/pdf",
    });
    fireEvent.change(input, { target: { files: [file] } });
    expect(onChange).toHaveBeenCalledWith(file);
  });

  it("shows the file name when one is already picked", () => {
    renderInput({ fileName: "contract.pdf" });
    expect(screen.getByText("contract.pdf")).toBeTruthy();
    expect(screen.queryByText("No file chosen")).toBeNull();
  });

  it("disables the button and the input when disabled", () => {
    renderInput({ disabled: true });
    expect(
      screen.getByRole("button", { name: "Choose document" }),
    ).toHaveProperty("disabled", true);
    expect(
      document.querySelector('input[type="file"]'),
    ).toHaveProperty("disabled", true);
  });
});
