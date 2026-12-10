import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const PUBLIC_DIR = join(__dirname, "public");

/**
 * The static AI-cheat-sheet assets (#277): llms.txt and robots.txt are
 * served from the site root by Next.js out of frontend/public.
 */
describe("public AI assets (#277)", () => {
  it("llms.txt lists what the product is, what it costs, and its limits", () => {
    const text = readFileSync(join(PUBLIC_DIR, "llms.txt"), "utf8");
    expect(text).toContain("photographic witness");
    expect(text).toContain("$5/month or $50/year");
    expect(text).toContain("Free: $0");
    expect(text).toContain("up to 2 signers");
    expect(text).toContain("Up to 20 signers");
    expect(text).toContain("100 MB");
    expect(text).toContain("5 GB");
    expect(text).toContain("30 days");
    expect(text).toContain("25 MB");
    expect(text).toContain("not certificate-based (PKI)");
    // Links only to pages that exist in the app.
    expect(text).toContain("https://getsignseen.com/");
    expect(text).toContain("https://getsignseen.com/verify");
    expect(text).toContain("https://getsignseen.com/support");
    expect(text).toContain("https://getsignseen.com/terms");
    expect(text).toContain("https://getsignseen.com/privacy");
    expect(text).toContain("https://getsignseen.com/ai-info");
    expect(text).not.toContain("/pricing");
  });

  it("robots.txt does not block AI crawlers", () => {
    const text = readFileSync(join(PUBLIC_DIR, "robots.txt"), "utf8");
    for (const bot of [
      "GPTBot",
      "ClaudeBot",
      "Google-Extended",
      "PerplexityBot",
    ]) {
      expect(text).toContain(`User-agent: ${bot}`);
      const block = text.split(`User-agent: ${bot}`)[1].split("User-agent:")[0];
      expect(block).toContain("Allow: /");
      expect(block).not.toContain("Disallow:");
    }
  });
});
