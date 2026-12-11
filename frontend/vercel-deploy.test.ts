import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const FRONTEND_DIR = __dirname;
const REPO_DIR = join(__dirname, "..");

/**
 * One-click deploy to Vercel (#274): the button in the README, the
 * config in frontend/vercel.json, and the guide in docs/vercel.md
 * must agree with each other and with what the app actually needs.
 */
describe("Vercel deploy (#274)", () => {
  it("vercel.json pins the Next.js framework", () => {
    const config = JSON.parse(
      readFileSync(join(FRONTEND_DIR, "vercel.json"), "utf8"),
    );
    expect(config.framework).toBe("nextjs");
  });

  it("vercel.json denies framing except on the embed route", () => {
    const raw = readFileSync(join(FRONTEND_DIR, "vercel.json"), "utf8");
    const config = JSON.parse(raw);
    const entries = config.headers ?? [];
    const framing = entries.filter(
      (entry: { source: string }) => !entry.source.startsWith("/embed"),
    );
    const embed = entries.filter((entry: { source: string }) =>
      entry.source.startsWith("/embed"),
    );
    expect(framing.length).toBeGreaterThan(0);
    expect(embed.length).toBeGreaterThan(0);
    // Embedded signing needs iframes: the embed entries carry no
    // framing ban, every other entry denies framing.
    for (const entry of embed) {
      const keys = entry.headers.map((h: { key: string }) =>
        h.key.toLowerCase(),
      );
      expect(keys).not.toContain("x-frame-options");
    }
    for (const entry of framing) {
      const deny = entry.headers.find(
        (h: { key: string }) => h.key.toLowerCase() === "x-frame-options",
      );
      expect(deny?.value).toBe("DENY");
    }
  });

  it("README deploy button points at this repo with frontend as root", () => {
    const readme = readFileSync(join(REPO_DIR, "README.md"), "utf8");
    const match = readme.match(
      /\(https:\/\/vercel\.com\/new\/clone\?[^)\s]+\)/,
    );
    expect(match).not.toBeNull();
    const url = new URL(match![0].slice(1, -1));
    expect(url.searchParams.get("repository-url")).toBe(
      "https://github.com/OriginDevIT/SignSeen",
    );
    expect(url.searchParams.get("root-directory")).toBe("frontend");
    expect(url.searchParams.get("project-name")).toBe("signseen");
    expect(url.searchParams.get("envLink")).toContain("docs/vercel.md");
    const env = url.searchParams.get("env") ?? "";
    expect(env.split(",")).toContain("NEXT_PUBLIC_API_URL");
  });

  it("every env var the button prompts for is documented in docs/vercel.md", () => {
    const readme = readFileSync(join(REPO_DIR, "README.md"), "utf8");
    const match = readme.match(
      /\(https:\/\/vercel\.com\/new\/clone\?[^)\s]+\)/,
    );
    const url = new URL(match![0].slice(1, -1));
    const env = (url.searchParams.get("env") ?? "").split(",");
    const guide = readFileSync(join(REPO_DIR, "docs", "vercel.md"), "utf8");
    expect(env.length).toBeGreaterThan(0);
    for (const name of env) {
      expect(guide).toContain(name);
    }
  });

  it("docs/vercel.md covers the database, storage, and mail dependencies", () => {
    const guide = readFileSync(join(REPO_DIR, "docs", "vercel.md"), "utf8");
    // The deploy is frontend-only; the guide must say so.
    expect(guide).toContain("web app only");
    // Database lives with the API host.
    expect(guide).toContain("Postgres");
    expect(guide).toContain("DATABASE_URL");
    // Storage lives on the API host's disk, not on Vercel.
    expect(guide).toContain("MEDIA_ROOT");
    expect(guide).toContain("100 MB");
    expect(guide).toContain("5 GB");
    // Mail is SMTP on the API host; without it signers get no copies.
    expect(guide).toContain("EMAIL_HOST");
    expect(guide).toContain("signers receive no copies");
    // The API side must allow the Vercel origin and build links from it.
    expect(guide).toContain("CORS_ALLOWED_ORIGINS");
    expect(guide).toContain("FRONTEND_URL");
    // Limits and costs are documented, with pricing pointed at Vercel.
    expect(guide).toContain("Hobby");
    expect(guide).toContain("Pro");
    expect(guide).toContain("https://vercel.com/pricing");
    // The fresh-account end-to-end test status is stated honestly.
    expect(guide).toContain("Fresh-account end-to-end test");
  });

  it("docs/vercel.md links the API-host deploy options, not stale branches", () => {
    const guide = readFileSync(join(REPO_DIR, "docs", "vercel.md"), "utf8");
    expect(guide).toContain("docs/self-hosting.md");
    expect(guide).not.toMatch(/fix\/[a-z0-9-]+/);
  });
});
