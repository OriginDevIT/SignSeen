import { describe, expect, it } from "vitest";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

const FRONTEND_DIR = __dirname;
const REPO_DIR = join(__dirname, "..");

/**
 * One-click deploy to GCP (#272): the Terraform template
 * (gcp/main.tf), the deploy script (gcp/deploy.sh), the guide in
 * docs/gcp.md, and the README section must agree with each other
 * and with what the app actually needs.
 *
 * Four GCP facts shape this deploy and the assertions below.
 * Deployment Manager is end-of-life (support ended 31 March 2026),
 * so Terraform is the template mechanism, not a Deployment Manager
 * config. Cloud Run has no build-from-repo step, so the deployer
 * builds and pushes the two images - the services cannot be created
 * until the API image is pushed. NEXT_PUBLIC_API_URL is baked into
 * the web image at build time, so the web image is built only after
 * the API service exists, and the API learns the web URL on a
 * second apply. And the database is reached over its public IP
 * with password auth: the app reads one DATABASE_URL string, so the
 * template composes it into a Secret Manager secret instead of
 * passing the password as a plain environment value.
 */
describe("GCP deploy (#272)", () => {
  const template = () =>
    readFileSync(join(REPO_DIR, "gcp", "main.tf"), "utf8");
  const script = () =>
    readFileSync(join(REPO_DIR, "gcp", "deploy.sh"), "utf8");
  const guide = () => readFileSync(join(REPO_DIR, "docs", "gcp.md"), "utf8");
  const readme = () => readFileSync(join(REPO_DIR, "README.md"), "utf8");
  const dockerfile = () =>
    readFileSync(join(FRONTEND_DIR, "Dockerfile"), "utf8");

  it("the template defines the API service: gunicorn, healthcheck, secret env", () => {
    const file = template();
    expect(file).toContain("google_cloud_run_v2_service");
    expect(file).toContain('"signseen-api"');
    // The command is a list, not one string: the API runs gunicorn
    // with two workers and a 180-second timeout, the same command
    // as the other one-click paths. Cloud Run sets PORT to the
    // container port, so gunicorn binds 0.0.0.0:8080.
    expect(file).toContain('"gunicorn"');
    expect(file).toContain('"config.wsgi:application"');
    expect(file).toContain('"--bind"');
    expect(file).toContain('"0.0.0.0:8080"');
    expect(file).toContain('"--workers"');
    expect(file).toContain('"2"');
    expect(file).toContain("container_port = 8080");
    expect(file).toContain('path = "/api/health/"');
    // TLS terminates at the Google edge, and Cloud Run always
    // serves HTTPS, so secure cookies and HSTS are on
    // unconditionally - there is no plain-HTTP stack to flip them
    // for, unlike the AWS path.
    expect(file).toContain("DJANGO_BEHIND_TLS_PROXY");
    expect(file).toContain("DJANGO_HSTS_SECONDS");
    expect(file).toContain('"31536000"');
    // The API builds links and allows CORS from the web origin.
    expect(file).toContain("FRONTEND_URL");
    expect(file).toContain("CORS_ALLOWED_ORIGINS");
    // The database URL and the secret key reach the container as
    // Secret Manager references, never as plain values.
    expect(file).toContain("secret_key_ref");
    expect(file).toContain("signseen-database-url");
    expect(file).toContain("signseen-django-secret-key");
    // Explicit host list (the app refuses the wildcard when DEBUG
    // is off): the Cloud Run suffix on the API, localhost on the
    // jobs. The startup probe needs no entry - /api/health/
    // answers without host validation.
    expect(file).toMatch(/DJANGO_ALLOWED_HOSTS\s+= ".run.app"/);
    expect(file).toMatch(/DJANGO_ALLOWED_HOSTS\s+= "localhost"/);
    // Both services are public: browsers call the API directly
    // on its own origin.
    expect(file).toContain('member   = "allUsers"');
  });

  it("the template defines the web service with a build-time API URL", () => {
    const file = template();
    expect(file).toContain('"signseen-web"');
    expect(file).toContain("container_port = 3000");
    expect(file).toContain('path = "/"');
    // NEXT_PUBLIC_API_URL is a build-time value baked into the
    // image; the web service carries no runtime environment, and
    // the guide says to build the image after the API service
    // exists so the value names the real API origin. The web
    // container block therefore sets no env vars at all - and no
    // command override either, so the stand-in image used on the
    // first apply serves with its own CMD.
    const webSection = file
      .split('resource "google_cloud_run_v2_service" "web"')[1]
      .split("\nresource ")[0];
    expect(webSection).not.toContain("dynamic \"env\"");
    expect(webSection).not.toContain("command = ");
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

  it("the template provisions Cloud SQL Postgres and a GCS media bucket", () => {
    const file = template();
    expect(file).toContain("google_sql_database_instance");
    expect(file).toContain('"POSTGRES_16"');
    expect(file).toContain('tier              = "db-f1-micro"');
    // The database is not dropped silently: deletion protection
    // is on, and the guide says to back up before destroying.
    expect(file).toContain("deletion_protection = true");
    // The database is reached over its public IP with password
    // auth; the template says so and names the hardening option
    // in a comment instead of pretending otherwise.
    expect(file).toContain("public_ip_address");
    expect(file).toContain("0.0.0.0/0");
    // Media lives in a Cloud Storage bucket mounted at MEDIA_ROOT,
    // so documents survive redeploys - the opposite of the
    // DigitalOcean path. The mount needs the second-generation
    // execution environment.
    expect(file).toContain("google_storage_bucket");
    expect(file).toContain("EXECUTION_ENVIRONMENT_GEN2");
    expect(file).toContain("gcs {");
    expect(file).toContain('mount_path = "/app/media"');
  });

  it("the template runs migrations as a job and the five jobs on their self-hosting schedules", () => {
    const file = template();
    expect(file).toContain("google_cloud_run_v2_job");
    expect(file).toContain('"signseen-migrate"');
    // Cloud Scheduler cron has five fields; the webhook job keeps
    // its every-minute schedule here, unlike DigitalOcean.
    expect(file).toContain("google_cloud_scheduler_job");
    expect(file).toContain('schedule         = "15 3 * * *"');
    expect(file).toContain('schedule         = "30 3 * * *"');
    expect(file).toContain('schedule         = "0 * * * *"');
    expect(file).toContain('schedule         = "45 3 * * *"');
    expect(file).toContain('schedule         = "* * * * *"');
    for (const command of [
      "cleanup_expired",
      "send_expiry_alerts",
      "send_signing_reminders",
      "enforce_billing_lifecycle",
      "process_webhook_retries",
    ]) {
      expect(file).toContain(`"manage.py", "${command}"`);
    }
    expect(file).toContain('"manage.py", "migrate"');
    // Scheduler triggers each job through the Cloud Run Admin API,
    // with an OAuth token for the scheduler service account - the
    // pattern from Google's own sample.
    expect(file).toContain(":run");
    expect(file).toContain("oauth_token");
    expect(file).toContain("roles/run.developer");
    // Every job mounts the same media bucket as the API service,
    // so the file deletes in cleanup-expired and
    // enforce-billing-lifecycle actually delete the files.
    const jobSection = file.split(
      'resource "google_cloud_run_v2_job" "cleanup_expired"',
    )[1];
    expect(jobSection).toContain('mount_path = "/app/media"');
  });

  it("the deploy script builds and pushes the images in the right order", () => {
    const file = script();
    expect(file).toContain("terraform apply");
    expect(file).toContain("docker build");
    expect(file).toContain("docker push");
    // The API image is built and pushed before the first full
    // apply; the web image is built after the API service exists,
    // with NEXT_PUBLIC_API_URL naming the real API origin.
    expect(file).toContain("NEXT_PUBLIC_API_URL");
    expect(file).toContain("terraform output -raw api_url");
    expect(file).toContain("terraform output -raw web_url");
    // The stand-in web image is Google's public hello image, and
    // the script verifies it with a pull before the apply that
    // uses it.
    expect(file).toContain("us-docker.pkg.dev/cloudrun/container/hello:latest");
    expect(file).toContain('docker pull "$STANDIN_IMAGE"');
    // Migrations run as a one-off job execution, not in the
    // serving containers.
    expect(file).toContain("gcloud run jobs execute signseen-migrate");
    expect(file).toContain("--wait");
    // The script is strict and needs no placeholder: the project
    // comes from its argument or GOOGLE_CLOUD_PROJECT.
    expect(file).toContain("set -euo pipefail");
    expect(file).toContain("GOOGLE_CLOUD_PROJECT");
  });

  it("docs/gcp.md covers the database, storage, mail, jobs, limits, and costs", () => {
    const text = guide();
    expect(text).toContain("full stack");
    expect(text).toContain("gcp/main.tf");
    // Database is Cloud SQL Postgres; the smallest tier is named.
    expect(text).toContain("DATABASE_URL");
    expect(text).toContain("Cloud SQL");
    expect(text).toContain("db-f1-micro");
    // Storage is a Cloud Storage bucket and survives redeploys -
    // the opposite of the DigitalOcean binding limit.
    expect(text).toContain("MEDIA_ROOT");
    expect(text).toContain("Cloud Storage");
    expect(text).toContain("survive redeploy");
    // Mail needs an external SMTP account; without it signers get
    // no copies. GCP has no native SMTP service.
    expect(text).toContain("EMAIL_HOST");
    expect(text).toContain("signers receive no copies");
    // The API side must allow the web origin and build links from it.
    expect(text).toContain("CORS_ALLOWED_ORIGINS");
    expect(text).toContain("FRONTEND_URL");
    // The jobs run on schedule, including the webhook job every minute.
    expect(text).toContain("cleanup-expired");
    expect(text).toContain("enforce-billing-lifecycle");
    expect(text).toContain("process-webhook-retries");
    expect(text).toContain("Every minute");
    // Limits and costs are documented, with pricing pointed at GCP.
    expect(text).toContain("$10");
    expect(text).toContain("https://cloud.google.com/run/pricing");
    expect(text).toContain("https://cloud.google.com/sql/pricing/");
    // No Deploy button is shipped: the Cloud Run Button deploys
    // one service only, and Open in Cloud Shell gives this repo
    // no credentials - and the guide says so instead of carrying
    // a placeholder link.
    expect(text).toContain("Cloud Run Button");
    expect(text).toContain("Open in Cloud Shell");
    expect(text).not.toContain("deploy.cloud.run/?");
    expect(text).not.toContain("cloudshell_git_repo");
    // Deployment Manager is end-of-life, so the template is
    // Terraform - and the guide says so.
    expect(text).toContain("Deployment Manager");
    expect(text).toContain("Terraform");
    // The fresh-account end-to-end test status is stated honestly.
    expect(text).toContain("Fresh-account end-to-end test");
    // The guide names no stale branches.
    expect(text).not.toMatch(/fix\/[a-z0-9-]+/);
    // No AGPL in the new files: the license is GPL-3.0.
    expect(text).not.toContain("AGPL");
    expect(text).not.toContain("Affero");
  });

  it("the template and the script carry no AGPL or commercial-license text", () => {
    for (const file of [template(), script()]) {
      expect(file).not.toContain("AGPL");
      expect(file).not.toContain("Affero");
      expect(file).not.toMatch(/commercial.license/i);
    }
    expect(template()).toContain("GPL-3.0");
    expect(script()).toContain("GPL-3.0");
  });

  it("README documents the GCP path with no placeholder button", () => {
    const text = readme();
    expect(text).toContain("GCP");
    expect(text).toContain("docs/gcp.md");
    expect(text).toContain("gcp/main.tf");
    expect(text).toMatch(/About\s+\$10 a month/);
    expect(text).toContain("documents survive redeploys");
    // No Deploy button until GCP offers one that provisions a
    // full stack - and no placeholder code in any link the README
    // ships (the `<project-id>` in the deploy command is a CLI
    // argument, not a link).
    expect(text).not.toContain("deploy.cloud.run");
    expect(text).not.toContain("cloudshell_git_repo");
    expect(text).not.toMatch(/https?:\/\/[^ \n]*</);
    expect(existsSync(join(REPO_DIR, "gcp", "main.tf"))).toBe(true);
    expect(existsSync(join(REPO_DIR, "gcp", "deploy.sh"))).toBe(true);
    expect(existsSync(join(REPO_DIR, "docs", "gcp.md"))).toBe(true);
  });
});
