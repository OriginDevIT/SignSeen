import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import nextConfig from "./next.config";

/**
 * Security headers: framing denied everywhere except `/embed/*`,
 * which stays frameable by https parents. `next.config.ts` carries
 * the policy; `vercel.json` mirrors it for the Vercel deployment
 * shape and must not conflict with it.
 */

type HeaderEntry = {
  source: string;
  headers: { key: string; value: string }[];
};

function headerMap(entry: HeaderEntry): Map<string, string> {
  return new Map(entry.headers.map((h) => [h.key.toLowerCase(), h.value]));
}

function directive(csp: string, name: string): string {
  const found = csp
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith(`${name} `));
  if (!found) throw new Error(`missing CSP directive ${name}`);
  return found.slice(name.length + 1);
}

async function nextEntries(): Promise<HeaderEntry[]> {
  if (!nextConfig.headers) throw new Error("next.config has no headers()");
  return (await nextConfig.headers()) as HeaderEntry[];
}

function vercelEntries(): HeaderEntry[] {
  const config = JSON.parse(
    readFileSync(join(__dirname, "vercel.json"), "utf8")
  );
  return config.headers as HeaderEntry[];
}

describe("security headers in next.config.ts", () => {
  it("covers all routes with the embed exception", async () => {
    const entries = await nextEntries();
    expect(entries).toHaveLength(2);
    const [all, embed] = entries;
    expect(all.source).toContain("(?!embed");
    expect(embed.source).toBe("/embed/:path*");
  });

  it("denies framing outside the embed route", async () => {
    const [all] = await nextEntries();
    const headers = headerMap(all);
    expect(headers.get("x-frame-options")).toBe("DENY");
    expect(directive(headers.get("content-security-policy")!, "frame-ancestors")).toBe(
      "'none'"
    );
  });

  it("keeps the embed route frameable by https parents only", async () => {
    const [, embed] = await nextEntries();
    const headers = headerMap(embed);
    expect(headers.has("x-frame-options")).toBe(false);
    const ancestors = directive(
      headers.get("content-security-policy")!,
      "frame-ancestors"
    );
    expect(ancestors).toContain("https:");
    expect(ancestors).toContain("http://localhost:*");
    expect(ancestors).not.toMatch(/(^|\s)http:(\s|$)/);
    expect(ancestors).not.toMatch(/(^|\s)\*(\s|$)/);
  });

  it("sets nosniff, referrer, and camera permissions on both entries", async () => {
    for (const entry of await nextEntries()) {
      const headers = headerMap(entry);
      expect(headers.get("x-content-type-options")).toBe("nosniff");
      expect(headers.get("referrer-policy")).toBe(
        "strict-origin-when-cross-origin"
      );
      expect(headers.get("permissions-policy")).toContain("camera=(self)");
      expect(headers.get("permissions-policy")).toContain("microphone=()");
    }
  });

  it("allows the widget, Google sign-in, Stripe, and the API origin", async () => {
    const [all] = await nextEntries();
    const csp = headerMap(all).get("content-security-policy")!;
    // Support chat widget loader and its service hosts.
    expect(directive(csp, "script-src")).toContain(
      "https://*.leadconnectorhq.com"
    );
    expect(directive(csp, "connect-src")).toContain(
      "https://*.leadconnectorhq.com"
    );
    expect(directive(csp, "connect-src")).toContain(
      "wss://*.leadconnectorhq.com"
    );
    // Google sign-in script and button frame.
    expect(directive(csp, "script-src")).toContain(
      "https://accounts.google.com"
    );
    expect(directive(csp, "frame-src")).toContain(
      "https://accounts.google.com"
    );
    // Stripe checkout and billing-portal redirects.
    expect(directive(csp, "form-action")).toContain(
      "https://checkout.stripe.com"
    );
    expect(directive(csp, "form-action")).toContain(
      "https://billing.stripe.com"
    );
    // Configured API origin (the development default in tests) and
    // the ceremony's data/blob images.
    expect(directive(csp, "connect-src")).toContain("http://localhost:8000");
    expect(directive(csp, "img-src")).toContain("http://localhost:8000");
    expect(directive(csp, "img-src")).toContain("data:");
    expect(directive(csp, "img-src")).toContain("blob:");
    // Next.js inline runtime and inline styles.
    expect(directive(csp, "script-src")).toContain("'unsafe-inline'");
    expect(directive(csp, "style-src")).toContain("'unsafe-inline'");
    expect(directive(csp, "object-src")).toBe("'none'");
    expect(directive(csp, "default-src")).toBe("'self'");
  });
});

describe("security headers in vercel.json", () => {
  it("mirrors the framing rule with the embed exception", () => {
    const entries = vercelEntries();
    const framing = entries.filter((e) => !e.source.startsWith("/embed"));
    const embed = entries.filter((e) => e.source.startsWith("/embed"));
    expect(framing.length).toBeGreaterThan(0);
    expect(embed.length).toBeGreaterThan(0);
    for (const entry of framing) {
      const headers = headerMap(entry);
      expect(headers.get("x-frame-options")).toBe("DENY");
      expect(
        directive(headers.get("content-security-policy")!, "frame-ancestors")
      ).toBe("'none'");
    }
    for (const entry of embed) {
      const headers = headerMap(entry);
      expect(headers.has("x-frame-options")).toBe(false);
      expect(
        directive(headers.get("content-security-policy")!, "frame-ancestors")
      ).toContain("https:");
    }
  });

  it("does not conflict with next.config.ts on shared headers", async () => {
    const [nextAll] = await nextEntries();
    const nextHeaders = headerMap(nextAll);
    for (const entry of vercelEntries()) {
      const headers = headerMap(entry);
      for (const key of [
        "x-content-type-options",
        "referrer-policy",
        "permissions-policy",
      ]) {
        expect(headers.get(key)).toBe(nextHeaders.get(key));
      }
    }
  });
});
