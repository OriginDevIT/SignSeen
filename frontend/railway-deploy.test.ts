import { describe, expect, it } from "vitest";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

const FRONTEND_DIR = __dirname;
const REPO_DIR = join(__dirname, "..");

/**
 * One-click deploy to Railway (#279): the Infrastructure as Code
 * file in .railway/railway.ts, the guide in docs/railway.md, and the
 * README section must agree with each other and with what the app
 * actually needs.
 *
 * Railway Config as Code (railway.json / railway.toml) is deprecated
 * and stops being read on 2027-01-01, so this deploy is defined with
 * Infrastructure as Code instead - there is deliberately no
 * railway.json anywhere in the repo.
 */
describe("Railway deploy (#279)", () => {
  const iac = () =>
    readFileSync(join(REPO_DIR, ".railway", "railway.ts"), "utf8");
  const guide = () =>
    readFileSync(join(REPO_DIR, "docs", "railway.md"), "utf8");
  const readme = () => readFileSync(join(REPO_DIR, "README.md"), "utf8");

  it("the IaC file defines the full stack: api, web, Postgres, Redis, volume", () => {
    const file = iac();
    expect(file).toContain('postgres("postgres")');
    expect(file).toContain('redis("redis")');
    expect(file).toContain('volume("media"');
    expect(file).toContain('service("api"');
    expect(file).toContain('service("web"');
    // Media lives on the volume at MEDIA_ROOT.
    expect(file).toContain('"/app/media"');
    // The API migrates before traffic switches, and serves gunicorn
    // on Railway's PORT.
    expect(file).toContain("python manage.py migrate");
    expect(file).toContain("gunicorn");
    expect(file).toContain("0.0.0.0:$PORT");
    // Healthchecks hit the real endpoints.
    expect(file).toContain("/api/health/");
    // Railway's healthchecker uses this host; without it Django
    // answers the check with 400.
    expect(file).toContain("healthcheck.railway.app");
  });

  it("the IaC file wires the database, cache, and secret by reference", () => {
    const file = iac();
    expect(file).toContain("db.env.DATABASE_URL");
    expect(file).toContain("cache.env.REDIS_URL");
    // Generated once per environment on first apply.
    expect(file).toContain("${{secret(50)}}");
    // Cron services share the API's secret key, so stored webhook
    // and two-step secrets decrypt identically.
    expect(file).toContain("api.env.DJANGO_SECRET_KEY");
    // The web build bakes in the API origin; the API builds links
    // and allows CORS from the web origin.
    expect(file).toContain("${{api.RAILWAY_PUBLIC_DOMAIN}}");
    expect(file).toContain("${{web.RAILWAY_PUBLIC_DOMAIN}}");
  });

  it("the IaC file defines all five lifecycle jobs as cron services", () => {
    const file = iac();
    for (const [name, schedule, command] of [
      ["cleanup-expired", "15 3 * * *", "python manage.py cleanup_expired"],
      ["send-expiry-alerts", "30 3 * * *", "python manage.py send_expiry_alerts"],
      ["send-signing-reminders", "0 * * * *", "python manage.py send_signing_reminders"],
      ["enforce-billing-lifecycle", "45 3 * * *", "python manage.py enforce_billing_lifecycle"],
      ["process-webhook-retries", "* * * * *", "python manage.py process_webhook_retries"],
    ]) {
      expect(file).toContain(`"${name}"`);
      expect(file).toContain(`"${schedule}"`);
      expect(file).toContain(`"${command}"`);
    }
  });

  it("no railway.json anywhere: Config as Code is deprecated", () => {
    const file = iac();
    // The file itself says why it is not railway.json.
    expect(file).toContain("deprecated");
    expect(file).toContain("2027-01-01");
    // And no Config as Code file exists anywhere in the repo.
    for (const rel of [
      "railway.json",
      "railway.toml",
      join("backend", "railway.json"),
      join("frontend", "railway.json"),
    ]) {
      expect(existsSync(join(REPO_DIR, rel))).toBe(false);
    }
  });

  it("README documents the Railway path and links the guide", () => {
    const text = readme();
    expect(text).toContain("Railway");
    expect(text).toContain("docs/railway.md");
    // The Deploy button needs a published template, which only the
    // owner can mint - the README must not pretend a button URL
    // exists before the template does.
    expect(text).toContain("template");
    expect(text).not.toMatch(/railway\.com\/deploy\/[a-z0-9-]+/);
  });

  it("docs/railway.md covers the database, storage, and mail dependencies", () => {
    const text = guide();
    // The deploy is the full stack, not frontend-only.
    expect(text).toContain("full stack");
    // Database is Railway-managed Postgres.
    expect(text).toContain("Postgres");
    expect(text).toContain("DATABASE_URL");
    // Storage is the media volume, with the freemium caps.
    expect(text).toContain("MEDIA_ROOT");
    expect(text).toContain("100 MB");
    expect(text).toContain("5 GB");
    // Mail needs an external SMTP account; without it signers get no copies.
    expect(text).toContain("EMAIL_HOST");
    expect(text).toContain("signers receive no copies");
    // The API side must allow the web origin and build links from it.
    expect(text).toContain("CORS_ALLOWED_ORIGINS");
    expect(text).toContain("FRONTEND_URL");
    // The volume caveat for the file-deleting cron jobs is stated.
    expect(text).toContain("cleanup-expired");
    expect(text).toContain("enforce-billing-lifecycle");
    expect(text).toContain("One service per volume");
    // Limits and costs are documented, with pricing pointed at Railway.
    expect(text).toContain("Hobby");
    expect(text).toContain("Pro");
    expect(text).toContain("https://railway.com/pricing");
    // The fresh-account end-to-end test status is stated honestly.
    expect(text).toContain("Fresh-account end-to-end test");
  });

  it("docs/railway.md links the IaC file and names no stale branches", () => {
    const text = guide();
    expect(text).toContain(".railway/railway.ts");
    expect(text).toContain("docs/self-hosting.md");
    expect(text).not.toMatch(/fix\/[a-z0-9-]+/);
  });
});
