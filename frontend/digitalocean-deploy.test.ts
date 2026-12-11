import { describe, expect, it } from "vitest";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

const FRONTEND_DIR = __dirname;
const REPO_DIR = join(__dirname, "..");

/**
 * One-click deploy to DigitalOcean App Platform (#282): the app spec
 * (.do/app.yaml, for doctl and dashboard import) and the button
 * template (.do/deploy.template.yaml, the same spec nested under
 * `spec:` with `git:` sources), the guide in docs/digitalocean.md,
 * and the README section must agree with each other and with what
 * the app actually needs.
 *
 * Two DigitalOcean facts shape this deploy and the assertions below.
 * App Platform has no persistent volumes, so uploaded documents live
 * on the API container's ephemeral disk and are wiped on every
 * redeploy - the guide must say so, and must not pretend a volume
 * exists. And App Platform health checks arrive at the container's
 * internal IP, but /api/health/ answers without host validation,
 * so the spec sets an explicit DJANGO_ALLOWED_HOSTS (the app
 * refuses the wildcard when DEBUG is off).
 */
describe("DigitalOcean deploy (#282)", () => {
  const appSpec = () =>
    readFileSync(join(REPO_DIR, ".do", "app.yaml"), "utf8");
  const template = () =>
    readFileSync(join(REPO_DIR, ".do", "deploy.template.yaml"), "utf8");
  const guide = () =>
    readFileSync(join(REPO_DIR, "docs", "digitalocean.md"), "utf8");
  const readme = () => readFileSync(join(REPO_DIR, "README.md"), "utf8");
  const dockerfile = () =>
    readFileSync(join(FRONTEND_DIR, "Dockerfile"), "utf8");

  it("the app spec defines the API service: gunicorn, /api route, healthcheck", () => {
    const file = appSpec();
    expect(file).toContain("name: signseen");
    expect(file).toContain("name: api");
    expect(file).toContain(
      "gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 2 --timeout 180",
    );
    expect(file).toContain("http_port: 8000");
    expect(file).toContain("http_path: /api/health/");
    // The edge routes /api/* here with the prefix kept, so the API
    // sees its own paths.
    expect(file).toContain("path: /api");
    expect(file).toContain("preserve_path_prefix: true");
    expect(file).toContain("instance_size_slug: apps-s-1vcpu-1gb");
    // TLS terminates at the DigitalOcean edge.
    expect(file).toContain('DJANGO_BEHIND_TLS_PROXY');
    // The API builds links and allows CORS from the app's own URL.
    expect(file).toContain("FRONTEND_URL");
    expect(file).toContain("CORS_ALLOWED_ORIGINS");
    expect(file).toContain("value: ${APP_URL}");
    // The database is bound, not hand-edited.
    expect(file).toContain("value: ${db.DATABASE_URL}");
    // The secret key is a placeholder the deployer must replace.
    expect(file).toContain("DJANGO_SECRET_KEY");
    expect(file).toContain("replace-with-a-generated-secret-before-deploying");
    // Explicit host list (the app refuses the wildcard when DEBUG
    // is off): the App Platform suffix on the API, localhost on
    // the jobs. Health checks need no entry - /api/health/
    // answers without host validation.
    expect(file).toMatch(/- key: DJANGO_ALLOWED_HOSTS/);
    expect(file).toContain("value: .ondigitalocean.app");
    expect(file).toContain("value: localhost");
    // A blank EMAIL_BACKEND would break mail sending instead of
    // falling back to the console backend, so the spec must omit
    // it rather than blank it.
    expect(file).not.toMatch(/- key: EMAIL_BACKEND/);
  });

  it("the app spec defines the web service with a build-time API URL", () => {
    const file = appSpec();
    expect(file).toContain("name: web");
    expect(file).toContain("http_port: 3000");
    expect(file).toContain("http_path: /");
    expect(file).toContain("instance_size_slug: apps-s-1vcpu-0.5gb");
    // NEXT_PUBLIC_API_URL is a build-time value: bindables are not
    // available to Dockerfile builds, so the spec carries a
    // placeholder the deployer replaces after the app exists.
    expect(file).toContain("NEXT_PUBLIC_API_URL");
    expect(file).toContain("scope: BUILD_TIME");
    expect(file).toContain("https://<your-app>.ondigitalocean.app");
    expect(file).toContain("NEXT_PUBLIC_GOOGLE_CLIENT_ID");
    expect(file).toContain("NEXT_PUBLIC_GHL_CHAT_WIDGET_ID");
  });

  it("the frontend Dockerfile declares the build args so they reach the build", () => {
    const file = dockerfile();
    // Undeclared build arguments are ignored by the Docker build;
    // without these lines the built site falls back to
    // http://localhost:8000 and every API call fails.
    expect(file).toContain("ARG NEXT_PUBLIC_API_URL");
    expect(file).toContain("ARG NEXT_PUBLIC_GOOGLE_CLIENT_ID");
    expect(file).toContain("ARG NEXT_PUBLIC_GHL_CHAT_WIDGET_ID");
  });

  it("the app spec runs migrations pre-deploy and the five jobs on schedule", () => {
    const file = appSpec();
    expect(file).toContain("name: migrate");
    expect(file).toContain("kind: PRE_DEPLOY");
    expect(file).toContain("run_command: python manage.py migrate");
    expect(file).toContain("name: cleanup-expired");
    expect(file).toContain('cron: "15 3 * * *"');
    expect(file).toContain("name: send-expiry-alerts");
    expect(file).toContain('cron: "30 3 * * *"');
    expect(file).toContain("name: send-signing-reminders");
    expect(file).toContain('cron: "0 * * * *"');
    expect(file).toContain("name: enforce-billing-lifecycle");
    expect(file).toContain('cron: "45 3 * * *"');
    expect(file).toContain("name: process-webhook-retries");
    // The self-hosting schedule is every minute; App Platform's
    // shortest cron interval is 15 minutes.
    expect(file).toContain('cron: "*/15 * * * *"');
    expect(file).not.toContain('cron: "* * * * *"');
    // Every job carries the database and the secret key, so stored
    // webhook and two-step secrets decrypt identically.
    for (const job of [
      "cleanup-expired",
      "send-expiry-alerts",
      "send-signing-reminders",
      "enforce-billing-lifecycle",
      "process-webhook-retries",
    ]) {
      const section = file.split(`name: ${job}`)[1].split("- name: ")[0];
      expect(section).toContain("DATABASE_URL");
      expect(section).toContain("DJANGO_SECRET_KEY");
    }
    // The database is the dev Postgres: no backups, deleted with
    // the app. No cache database - dev databases are Postgres-only.
    expect(file).toContain("engine: PG");
    expect(file).toContain('version: "16"');
    expect(file).toContain("production: false");
    expect(file).not.toContain("engine: REDIS");
    expect(file).not.toContain("engine: VALKEY");
  });

  it("the button template holds the same spec under spec: with git: sources", () => {
    const file = template();
    expect(file).toContain("spec:");
    expect(file).toContain(
      "repo_clone_url: https://github.com/OriginDevIT/SignSeen.git",
    );
    expect(file).toContain("branch: main");
    // No github: source blocks in the template - it uses git:
    // blocks (the header comment names github: only in prose).
    expect(file).not.toMatch(/^\s+github:/m);
    // Same components, jobs, schedules, and values as .do/app.yaml.
    for (const name of [
      "name: api",
      "name: web",
      "name: migrate",
      "name: cleanup-expired",
      "name: send-expiry-alerts",
      "name: send-signing-reminders",
      "name: enforce-billing-lifecycle",
      "name: process-webhook-retries",
    ]) {
      expect(file).toContain(name);
      expect(appSpec()).toContain(name);
    }
    for (const cron of [
      '"15 3 * * *"',
      '"30 3 * * *"',
      '"0 * * * *"',
      '"45 3 * * *"',
      '"*/15 * * * *"',
    ]) {
      expect(file).toContain(`cron: ${cron}`);
    }
    expect(file).toContain("replace-with-a-generated-secret-before-deploying");
    expect(file).toContain("https://<your-app>.ondigitalocean.app");
    expect(file).not.toMatch(/- key: EMAIL_BACKEND/);
    expect(file).toMatch(/- key: DJANGO_ALLOWED_HOSTS/);
    expect(file).toContain("value: .ondigitalocean.app");
  });

  it("docs/digitalocean.md covers the database, storage, mail, jobs, limits, and costs", () => {
    const text = guide();
    expect(text).toContain("full stack");
    expect(text).toContain(".do/app.yaml");
    expect(text).toContain(".do/deploy.template.yaml");
    // Database is the dev Postgres; the managed upgrade is named.
    expect(text).toContain("DATABASE_URL");
    expect(text).toContain("dev database");
    expect(text).toContain("managed Postgres");
    // Storage is ephemeral - the binding limit, stated plainly.
    expect(text).toContain("MEDIA_ROOT");
    expect(text).toContain("ephemeral");
    expect(text).toContain("no persistent");
    expect(text).toContain("100 MB");
    expect(text).toContain("5 GB");
    expect(text).toContain("25 MB");
    // Mail needs an external SMTP account; without it signers get no copies.
    expect(text).toContain("EMAIL_HOST");
    expect(text).toContain("signers receive no copies");
    // The API side must allow the web origin and build links from it.
    expect(text).toContain("CORS_ALLOWED_ORIGINS");
    expect(text).toContain("FRONTEND_URL");
    // The jobs run on schedule, with the 15-minute webhook limit.
    expect(text).toContain("cleanup-expired");
    expect(text).toContain("enforce-billing-lifecycle");
    expect(text).toContain("process-webhook-retries");
    expect(text).toContain("15 minutes");
    // Limits and costs are documented, with pricing pointed at DigitalOcean.
    expect(text).toContain("$24");
    expect(text).toContain("https://www.digitalocean.com/pricing/app-platform");
    // The fresh-account end-to-end test status is stated honestly.
    expect(text).toContain("Fresh-account end-to-end test");
    // The guide names no stale branches.
    expect(text).not.toMatch(/fix\/[a-z0-9-]+/);
  });

  it("README documents the DigitalOcean path with a real Deploy button", () => {
    const text = readme();
    expect(text).toContain("DigitalOcean");
    expect(text).toContain("docs/digitalocean.md");
    expect(text).toContain(
      "[![Deploy to DO](https://www.deploytodo.com/do-btn-blue.svg)](https://cloud.digitalocean.com/apps/new?repo=https://github.com/OriginDevIT/SignSeen/tree/main)",
    );
    expect(text).toContain("no persistent storage");
    // No placeholder code in the button URL: the button line names
    // the real repository and branch.
    const buttonLine = text
      .split("\n")
      .find((line) => line.includes("deploytodo.com/do-btn-blue.svg"));
    expect(buttonLine).toContain(
      "https://github.com/OriginDevIT/SignSeen/tree/main",
    );
    expect(buttonLine).not.toMatch(/<[a-z-]+>/);
    expect(existsSync(join(REPO_DIR, ".do", "app.yaml"))).toBe(true);
    expect(existsSync(join(REPO_DIR, ".do", "deploy.template.yaml"))).toBe(
      true,
    );
  });

});
