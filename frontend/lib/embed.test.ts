// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  buildEmbedUrl,
  getEmbedParentOrigin,
  isValidParentOrigin,
  listenForEmbedEvents,
  parseEmbedMessage,
  postEmbedEvent,
} from "./embed";

describe("buildEmbedUrl", () => {
  it("builds the embed URL for a token", () => {
    expect(buildEmbedUrl("https://getsignseen.com", "tok-1")).toBe(
      "https://getsignseen.com/embed/s/tok-1"
    );
  });

  it("tolerates a trailing slash on the base URL", () => {
    expect(buildEmbedUrl("https://getsignseen.com/", "tok-1")).toBe(
      "https://getsignseen.com/embed/s/tok-1"
    );
  });

  it("encodes the token and adds the parent origin", () => {
    expect(
      buildEmbedUrl(
        "https://getsignseen.com",
        "tok/1",
        "https://app.example.com"
      )
    ).toBe(
      "https://getsignseen.com/embed/s/tok%2F1?parent=https%3A%2F%2Fapp.example.com"
    );
  });
  it("omits an invalid parent origin instead of addressing events to it", () => {
    expect(
      buildEmbedUrl("https://getsignseen.com", "tok-1", "http://app.example.com")
    ).toBe("https://getsignseen.com/embed/s/tok-1");
    expect(buildEmbedUrl("https://getsignseen.com", "tok-1", "*")).toBe(
      "https://getsignseen.com/embed/s/tok-1"
    );
  });
});

describe("isValidParentOrigin", () => {
  it("accepts bare https origins and http localhost origins", () => {
    expect(isValidParentOrigin("https://app.example.com")).toBe(true);
    expect(isValidParentOrigin("https://app.example.com:8443")).toBe(true);
    expect(isValidParentOrigin("http://localhost:3000")).toBe(true);
    expect(isValidParentOrigin("http://127.0.0.1:3000")).toBe(true);
  });

  it("rejects http origins that are not localhost", () => {
    expect(isValidParentOrigin("http://app.example.com")).toBe(false);
    expect(isValidParentOrigin("http://app.example.com:8080")).toBe(false);
    expect(isValidParentOrigin("http://192.168.1.10:3000")).toBe(false);
    expect(isValidParentOrigin("*")).toBe(false);
  });

  it("rejects origins with a path, query, credentials, or bad scheme", () => {
    expect(isValidParentOrigin("https://app.example.com/embed")).toBe(false);
    expect(isValidParentOrigin("https://app.example.com/?x=1")).toBe(false);
    expect(isValidParentOrigin("https://user:pass@app.example.com")).toBe(false);
    expect(isValidParentOrigin("javascript:alert(1)")).toBe(false);
    expect(isValidParentOrigin("not a url")).toBe(false);
    expect(isValidParentOrigin(null)).toBe(false);
    expect(isValidParentOrigin(undefined)).toBe(false);
    expect(isValidParentOrigin("")).toBe(false);
  });
});

describe("getEmbedParentOrigin", () => {
  it("reads a valid parent parameter from the location", () => {
    window.history.replaceState(
      {},
      "",
      "/embed/s/tok-1?parent=https://app.example.com"
    );
    expect(getEmbedParentOrigin()).toBe("https://app.example.com");
  });

  it("returns null for a missing or invalid parent parameter", () => {
    window.history.replaceState({}, "", "/embed/s/tok-1");
    expect(getEmbedParentOrigin()).toBeNull();
    window.history.replaceState(
      {},
      "",
      "/embed/s/tok-1?parent=https://app.example.com/path"
    );
    expect(getEmbedParentOrigin()).toBeNull();
    window.history.replaceState(
      {},
      "",
      "/embed/s/tok-1?parent=http://app.example.com"
    );
    expect(getEmbedParentOrigin()).toBeNull();
  });
});

describe("parseEmbedMessage", () => {
  it("accepts each event shape", () => {
    expect(parseEmbedMessage({ type: "signseen:ready" })).toEqual({
      type: "signseen:ready",
    });
    expect(parseEmbedMessage({ type: "signseen:step", step: "sign" })).toEqual({
      type: "signseen:step",
      step: "sign",
    });
    expect(
      parseEmbedMessage({
        type: "signseen:signed",
        document_final: true,
        audit_seal: "abc",
        chain_valid: true,
      })
    ).toEqual({
      type: "signseen:signed",
      document_final: true,
      audit_seal: "abc",
      chain_valid: true,
    });
    expect(
      parseEmbedMessage({ type: "signseen:error", message: "gone" })
    ).toEqual({ type: "signseen:error", message: "gone" });
    expect(parseEmbedMessage({ type: "signseen:resize", height: 640 })).toEqual({
      type: "signseen:resize",
      height: 640,
    });
  });

  it("rejects anything that is not a well-formed embed event", () => {
    expect(parseEmbedMessage(null)).toBeNull();
    expect(parseEmbedMessage("signseen:ready")).toBeNull();
    expect(parseEmbedMessage({ type: "other:event" })).toBeNull();
    expect(parseEmbedMessage({ type: "signseen:step" })).toBeNull();
    expect(
      parseEmbedMessage({ type: "signseen:signed", document_final: true })
    ).toBeNull();
    expect(parseEmbedMessage({ type: "signseen:resize", height: "640" })).toBeNull();
  });
});

describe("postEmbedEvent", () => {
  it("posts to the parent with the given target origin", () => {
    const spy = vi.spyOn(window, "postMessage").mockImplementation(() => {});
    const ok = postEmbedEvent({ type: "signseen:ready" }, "https://app.example.com");
    expect(ok).toBe(true);
    expect(spy).toHaveBeenCalledWith(
      { type: "signseen:ready" },
      "https://app.example.com"
    );
    spy.mockRestore();
  });

  it("posts nothing without a valid parent origin, never to *", () => {
    const spy = vi.spyOn(window, "postMessage").mockImplementation(() => {});
    const event = {
      type: "signseen:signed",
      document_final: true,
      audit_seal: "abc",
      chain_valid: true,
    } as const;
    expect(postEmbedEvent(event, "*")).toBe(false);
    expect(postEmbedEvent(event, null)).toBe(false);
    expect(postEmbedEvent(event, undefined)).toBe(false);
    expect(postEmbedEvent(event, "http://app.example.com")).toBe(false);
    expect(postEmbedEvent(event, "not a url")).toBe(false);
    expect(spy).not.toHaveBeenCalled();
    spy.mockRestore();
  });
});

describe("listenForEmbedEvents", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("delivers events from the expected origin only", () => {
    const handler = vi.fn();
    const unsubscribe = listenForEmbedEvents("https://getsignseen.com", handler);

    window.dispatchEvent(
      new MessageEvent("message", {
        origin: "https://getsignseen.com",
        data: { type: "signseen:ready" },
      })
    );
    window.dispatchEvent(
      new MessageEvent("message", {
        origin: "https://evil.example.com",
        data: { type: "signseen:ready" },
      })
    );
    window.dispatchEvent(
      new MessageEvent("message", {
        origin: "https://getsignseen.com",
        data: { type: "not-an-embed-event" },
      })
    );
    expect(handler).toHaveBeenCalledTimes(1);
    expect(handler).toHaveBeenCalledWith({ type: "signseen:ready" });

    unsubscribe();
    window.dispatchEvent(
      new MessageEvent("message", {
        origin: "https://getsignseen.com",
        data: { type: "signseen:ready" },
      })
    );
    expect(handler).toHaveBeenCalledTimes(1);
  });
});
