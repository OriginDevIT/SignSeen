import { describe, expect, it } from "vitest";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

const FRONTEND_DIR = __dirname;
const REPO_DIR = join(__dirname, "..");

/**
 * One-click deploy to Fly.io (#281): the two fly.toml files
 * (backend/fly.toml for the Django API, frontend/fly.toml for the
 * Next.js web app), the guide in docs/flyio.md, and the README
 * section must agree with each other and with what the app
 * actually needs.
 *
 * Fly.io has no template or Deploy button URL, so there is
 * deliberately no button in the README or the guide: the one-click
 * path is the dashboard Launch UI, which deploys from the repo's
 * fly.toml files.
 */
describe("Fly.io deploy (#281)", () => {
  const apiToml = () =>
    readFileSync(join(REPO_DIR, "backend", "fly.toml"), "utf8");
  const webToml = () =>
    readFileSync(join(FRONTEND_DIR, "fly.toml"), "utf8");
  const guide = () =>
    readFileSync(join(REPO_DIR, "docs", "flyio.md"), "utf8");
  const readme = () => readFileSync(join(REPO_DIR, "README.md"), "utf8");

  it("the API fly.toml defines the Django app: gunicorn, migration, healthcheck, volume", () => {
    const file = apiToml();
    expect(file).toContain('app = "signseen-api"');
    expect(file).toContain("gunicorn config.wsgi:application");
    expect(file).toContain("0.0.0.0:8000");
    // Migrations run before the release rolls out.
    expect(file).toContain('release_command = "python manage.py migrate"');
    // Healthcheck hits the real endpoint.
    expect(file).toContain('path = "/api/health/"');
    expect(file).toContain("internal_port = 8000");
    // Media lives on the volume at MEDIA_ROOT.
    expect(file).toContain('source = "signseen_media"');
    expect(file).toContain('destination = "/app/media"');
    expect(file).toContain('initial_size = "5GB"');
    // TLS terminates at the Fly edge.
    expect(file).toContain('DJANGO_BEHIND_TLS_PROXY = "1"');
    // The API builds links and allows CORS from the web origin.
    expect(file).toContain('FRONTEND_URL = "https://signseen-web.fly.dev"');
    expect(file).toContain(
      'CORS_ALLOWED_ORIGINS = "https://signseen-web.fly.dev"',
    );
  });

  it("the web fly.toml defines the Next.js app and bakes in the API URL at build time", () => {
    const file = webToml();
    expect(file).toContain('app = "signseen-web"');
    expect(file).toContain("internal_port = 3000");
    expect(file).toContain('path = "/"');
    // NEXT_PUBLIC_API_URL is a build argument: secrets and runtime
    // variables are not visible to the Next.js build.
    expect(file).toContain("[build.args]");
    expect(file).toContain(
      'NEXT_PUBLIC_API_URL = "https://signseen-api.fly.dev"',
    );
    // The optional build-time values default to empty (unset).
    expect(file).toContain('NEXT_PUBLIC_GOOGLE_CLIENT_ID = ""');
    expect(file).toContain('NEXT_PUBLIC_GHL_CHAT_WIDGET_ID = ""');
  });

  it("the two fly.toml files name each other's default apps", () => {
    expect(apiToml()).toContain("signseen-web.fly.dev");
    expect(webToml()).toContain("signseen-api.fly.dev");
    // Both apps stay always on: a signing service must answer on
    // demand, not wake from stopped.
    expect(apiToml()).toContain('auto_stop_machines = "off"');
    expect(apiToml()).toContain("min_machines_running = 1");
    expect(webToml()).toContain('auto_stop_machines = "off"');
    expect(webToml()).toContain("min_machines_running = 1");
  });

  it("README documents the Fly.io path and links the guide, with no fake button", () => {
    const text = readme();
    expect(text).toContain("Fly.io");
    expect(text).toContain("docs/flyio.md");
    // Fly.io has no template system, so the README must not pretend
    // a button URL exists.
    expect(text).not.toMatch(/fly\.io\/deploy\/[a-z0-9-]+/);
    expect(text).not.toMatch(/Launch on Fly\.io\]\(http/);
  });

  it("docs/flyio.md covers the database, storage, and mail dependencies", () => {
    const text = guide();
    // The deploy is the full stack, not frontend-only.
    expect(text).toContain("full stack");
    // Database is Managed Postgres; the attach step sets DATABASE_URL.
    expect(text).toContain("Managed Postgres");
    expect(text).toContain("DATABASE_URL");
    expect(text).toContain("fly mpg attach");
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
    // The jobs run as scheduled machines, with the fuzzy-schedule
    // limit and the every-minute job stated honestly.
    expect(text).toContain("cleanup-expired");
    expect(text).toContain("enforce-billing-lifecycle");
    expect(text).toContain("process-webhook-retries");
    expect(text).toContain("fuzzy");
    expect(text).toContain("One machine per volume");
    // Limits and costs are documented, with pricing pointed at Fly.io.
    expect(text).toContain("Pay As You Go");
    expect(text).toContain("https://fly.io/pricing");
    // The fresh-account end-to-end test status is stated honestly.
    expect(text).toContain("Fresh-account end-to-end test");
  });

  it("docs/flyio.md links both fly.toml files and names no stale branches", () => {
    const text = guide();
    expect(text).toContain("backend/fly.toml");
    expect(text).toContain("frontend/fly.toml");
    expect(text).toContain("docs/self-hosting.md");
    expect(text).not.toMatch(/fix\/[a-z0-9-]+/);
  });

  it("no Deploy button URL is invented anywhere in the new files", () => {
    for (const text of [apiToml(), webToml(), guide(), readme()]) {
      expect(text).not.toMatch(/fly\.io\/launch\/[a-z0-9-]+/);
    }
    expect(existsSync(join(REPO_DIR, "backend", "fly.toml"))).toBe(true);
    expect(existsSync(join(FRONTEND_DIR, "fly.toml"))).toBe(true);
  });
});
