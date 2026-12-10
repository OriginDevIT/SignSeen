// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";

/** The host loader (`public/embed.js`) is a standalone script with
 * no imports, so this test evaluates the shipped file itself - the
 * assertions run against exactly what a host page loads. */
function loadEmbedJs() {
  // Vitest transforms import.meta.url, so resolve from the working
  // directory (the frontend root when tests run) instead.
  const code = readFileSync(join(process.cwd(), "public/embed.js"), "utf8");
  // Indirect eval keeps the script out of this module's scope; the
  // IIFE attaches to the jsdom window like a <script> tag would.
  (0, eval)(code);
  return (window as unknown as { SignSeenEmbed: { create: (o: never) => never } })
    .SignSeenEmbed;
}

describe("SignSeenEmbed loader (public/embed.js)", () => {
  afterEach(() => {
    document.body.innerHTML = "";
    delete (window as unknown as Record<string, unknown>).SignSeenEmbed;
    vi.restoreAllMocks();
  });

  it("requires container, src, and origin", () => {
    const loader = loadEmbedJs();
    const container = document.createElement("div");
    expect(() => (loader.create as (o: unknown) => unknown)({})).toThrow(
      /container/
    );
    expect(() =>
      (loader.create as (o: unknown) => unknown)({ container })
    ).toThrow(/src/);
    expect(() =>
      (loader.create as (o: unknown) => unknown)({
        container,
        src: "https://getsignseen.com/embed/s/tok-1",
      })
    ).toThrow(/origin/);
  });

  it("creates a camera-enabled iframe and routes origin-checked events", () => {
    const loader = loadEmbedJs();
    const container = document.createElement("div");
    document.body.appendChild(container);
    const onSigned = vi.fn();
    const onError = vi.fn();
    const onEvent = vi.fn();

    const handle = loader.create({
      container,
      src: "https://getsignseen.com/embed/s/tok-1?parent=https://app.example.com",
      origin: "https://getsignseen.com",
      onSigned,
      onError,
      onEvent,
    } as never) as {
      iframe: HTMLIFrameElement;
      destroy: () => void;
    };

    const iframe = container.querySelector("iframe");
    expect(iframe).not.toBeNull();
    expect(iframe?.getAttribute("allow")).toBe("camera");
    expect(iframe?.title).toBe("Sign document");
    expect(handle.iframe).toBe(iframe);

    window.dispatchEvent(
      new MessageEvent("message", {
        origin: "https://getsignseen.com",
        data: {
          type: "signseen:signed",
          document_final: true,
          audit_seal: "abc",
          chain_valid: true,
        },
      })
    );
    // A message from any other origin is dropped, not routed.
    window.dispatchEvent(
      new MessageEvent("message", {
        origin: "https://evil.example.com",
        data: { type: "signseen:error", message: "nope" },
      })
    );
    expect(onSigned).toHaveBeenCalledTimes(1);
    expect(onSigned).toHaveBeenCalledWith({
      type: "signseen:signed",
      document_final: true,
      audit_seal: "abc",
      chain_valid: true,
    });
    expect(onError).not.toHaveBeenCalled();
    expect(onEvent).toHaveBeenCalledTimes(1);

    handle.destroy();
    expect(container.querySelector("iframe")).toBeNull();
    window.dispatchEvent(
      new MessageEvent("message", {
        origin: "https://getsignseen.com",
        data: { type: "signseen:ready" },
      })
    );
    expect(onEvent).toHaveBeenCalledTimes(1);
  });

  it("auto-resizes the iframe on resize events", () => {
    const loader = loadEmbedJs();
    const container = document.createElement("div");
    document.body.appendChild(container);
    const handle = loader.create({
      container,
      src: "https://getsignseen.com/embed/s/tok-1",
      origin: "https://getsignseen.com",
    } as never) as { iframe: HTMLIFrameElement; destroy: () => void };
    expect(handle.iframe.style.height).toBe("720px");
    window.dispatchEvent(
      new MessageEvent("message", {
        origin: "https://getsignseen.com",
        data: { type: "signseen:resize", height: 900 },
      })
    );
    expect(handle.iframe.style.height).toBe("900px");
    handle.destroy();
  });
});
