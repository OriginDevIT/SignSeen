import { describe, expect, it } from "vitest";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

const FRONTEND_DIR = __dirname;
const REPO_DIR = join(__dirname, "..");

/**
 * One-click deploy to AWS (#271): the CloudFormation template
 * (aws/cloudformation.yaml), the guide in docs/aws.md, and the
 * README section must agree with each other and with what the app
 * actually needs.
 *
 * Three AWS facts shape this deploy and the assertions below.
 * CloudFormation has no build-from-repo step, so the deployer
 * builds and pushes the two images to the ECR repositories the
 * template creates - the services fail to pull until the push
 * lands. The load balancer health checks arrive at the container's
 * private IP, but /api/health/ answers without host validation,
 * so the template sets an explicit DJANGO_ALLOWED_HOSTS (the app
 * refuses the wildcard when DEBUG is off). And the
 * app's session cookies are Secure-flagged whenever DEBUG is off,
 * so a plain-HTTP stack must set DJANGO_SECURE_COOKIES to 0 or
 * nobody can sign in - the template flips it (and HSTS) on only
 * when a certificate is configured.
 */
describe("AWS deploy (#271)", () => {
  const template = () =>
    readFileSync(join(REPO_DIR, "aws", "cloudformation.yaml"), "utf8");
  const guide = () => readFileSync(join(REPO_DIR, "docs", "aws.md"), "utf8");
  const readme = () => readFileSync(join(REPO_DIR, "README.md"), "utf8");
  const dockerfile = () =>
    readFileSync(join(FRONTEND_DIR, "Dockerfile"), "utf8");

  it("the template defines the API service: gunicorn, /api routing, healthcheck", () => {
    const file = template();
    expect(file).toContain("AWS::ECS::Service");
    expect(file).toContain("AWS::ElasticLoadBalancingV2::LoadBalancer");
    expect(file).toContain("signseen-api");
    // The command is a YAML list, not one string: the API runs
    // gunicorn with two workers and a 180-second timeout, the same
    // command as the other one-click paths.
    expect(file).toContain("- gunicorn");
    expect(file).toContain("- config.wsgi:application");
    expect(file).toContain("- 0.0.0.0:8000");
    expect(file).toContain('- --workers');
    expect(file).toContain('- "2"');
    expect(file).toContain("ContainerPort: 8000");
    expect(file).toContain("HealthCheckPath: /api/health/");
    // The load balancer routes /api/* to the API service with the
    // prefix kept, so the API sees its own paths.
    expect(file).toContain("path-pattern");
    expect(file).toContain("/api/*");
    // TLS terminates at the load balancer.
    expect(file).toContain("DJANGO_BEHIND_TLS_PROXY");
    // The API builds links and allows CORS from the app's own URL.
    expect(file).toContain("FRONTEND_URL");
    expect(file).toContain("CORS_ALLOWED_ORIGINS");
    expect(file).toContain("${LoadBalancer.DNSName}");
    // The database is bound, not hand-edited.
    expect(file).toContain("${Database.Endpoint.Address}");
    // The secret key and database password are NoEcho parameters
    // the deployer must fill in.
    expect(file).toContain("DjangoSecretKey");
    expect(file).toContain("DBPassword");
    expect(file).toContain("NoEcho: true");
    // Explicit host list (the app refuses the wildcard when DEBUG
    // is off): the load balancer suffix, plus the custom domain on
    // an HTTPS stack. Health checks need no entry - /api/health/
    // answers without host validation.
    expect(file).toMatch(/- Name: DJANGO_ALLOWED_HOSTS/);
    expect(file).toContain(".elb.amazonaws.com");
  });

  it("the template defines the web service with a build-time API URL", () => {
    const file = template();
    expect(file).toContain("signseen-web");
    expect(file).toContain("ContainerPort: 3000");
    expect(file).toContain("HealthCheckPath: /");
    expect(file).toContain("npm");
    // NEXT_PUBLIC_API_URL is a build-time value baked into the
    // image; the web task definition carries no runtime
    // environment, and the guide says to build the image after
    // the stack exists so the value names the real app origin.
    expect(file).toContain("NEXT_PUBLIC_API_URL");
    expect(file).toContain("NEXT_PUBLIC_GOOGLE_CLIENT_ID");
    expect(file).toContain("NEXT_PUBLIC_GHL_CHAT_WIDGET_ID");
    const webSection = file.split("WebTaskDefinition:")[1].split("  # --- Load balancer")[0];
    expect(webSection).not.toContain("Environment:");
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

  it("the template provisions RDS Postgres and EFS media storage", () => {
    const file = template();
    expect(file).toContain("Engine: postgres");
    expect(file).toContain('EngineVersion: "16"');
    expect(file).toContain("DBInstanceClass: db.t4g.micro");
    expect(file).toContain("PubliclyAccessible: false");
    // The database is snapshotted, not dropped, if the stack is
    // deleted - and the EFS file system is retained, because it
    // holds signed documents.
    expect(file).toContain("DeletionPolicy: Snapshot");
    expect(file).toContain("DeletionPolicy: Retain");
    // Media lives on EFS, mounted at MEDIA_ROOT, so documents
    // survive redeploys - the opposite of the DigitalOcean path.
    expect(file).toContain("AWS::EFS::FileSystem");
    expect(file).toContain("ContainerPath: /app/media");
    expect(file).toContain("EFSVolumeConfiguration");
  });

  it("the template runs the five jobs on their self-hosting schedules", () => {
    const file = template();
    // EventBridge Scheduler cron has six fields; the webhook job
    // keeps its every-minute schedule here, unlike DigitalOcean.
    expect(file).toContain("AWS::Scheduler::Schedule");
    expect(file).toContain('"cron(15 3 * * ? *)"');
    expect(file).toContain('"cron(30 3 * * ? *)"');
    expect(file).toContain('"cron(0 * * * ? *)"');
    expect(file).toContain('"cron(45 3 * * ? *)"');
    expect(file).toContain('"cron(* * * * ? *)"');
    for (const command of [
      "cleanup_expired",
      "send_expiry_alerts",
      "send_signing_reminders",
      "enforce_billing_lifecycle",
      "process_webhook_retries",
    ]) {
      expect(file).toContain(`"python", "manage.py", "${command}"`);
    }
    // Every schedule runs the API task definition, so the jobs
    // share the API's database, secret key, and mail settings.
    expect(file).toContain("TaskDefinitionArn: !Ref ApiTaskDefinition");
  });

  it("the template flips secure cookies, HSTS, and the HTTPS redirect on only with a certificate", () => {
    const file = template();
    expect(file).toContain("CertificateArn");
    expect(file).toContain("UseHttps");
    // Plain HTTP without this would break sign-in: the app flags
    // session cookies Secure whenever DEBUG is off.
    expect(file).toContain("DJANGO_SECURE_COOKIES");
    expect(file).toContain('Value: !If [UseHttps, "1", "0"]');
    expect(file).toContain("DJANGO_HSTS_SECONDS");
    expect(file).toContain('Value: !If [UseHttps, "31536000", "0"]');
    // The app redirects to HTTPS by default when DEBUG is off;
    // a plain-HTTP stack must turn that off too.
    expect(file).toContain("DJANGO_SECURE_SSL_REDIRECT");
    // With a certificate, HTTP redirects to HTTPS.
    expect(file).toContain("Type: redirect");
    expect(file).toContain("StatusCode: HTTP_301");
  });

  it("docs/aws.md covers the database, storage, mail, jobs, limits, and costs", () => {
    const text = guide();
    expect(text).toContain("full stack");
    expect(text).toContain("aws/cloudformation.yaml");
    // Database is RDS Postgres; the managed upgrade is named.
    expect(text).toContain("DATABASE_URL");
    expect(text).toContain("RDS");
    expect(text).toContain("db.t4g.micro");
    // Storage is EFS and survives redeploys - the opposite of the
    // DigitalOcean binding limit.
    expect(text).toContain("MEDIA_ROOT");
    expect(text).toContain("EFS");
    expect(text).toContain("survive redeploy");
    // Mail needs an external SMTP account or SES; without it
    // signers get no copies. SES starts in the sandbox.
    expect(text).toContain("EMAIL_HOST");
    expect(text).toContain("signers receive no copies");
    expect(text).toContain("sandbox");
    // The API side must allow the web origin and build links from it.
    expect(text).toContain("CORS_ALLOWED_ORIGINS");
    expect(text).toContain("FRONTEND_URL");
    // The jobs run on schedule, including the webhook job every minute.
    expect(text).toContain("cleanup-expired");
    expect(text).toContain("enforce-billing-lifecycle");
    expect(text).toContain("process-webhook-retries");
    expect(text).toContain("Every minute");
    // Limits and costs are documented, with pricing pointed at AWS.
    expect(text).toContain("$65");
    expect(text).toContain("https://aws.amazon.com/fargate/pricing/");
    expect(text).toContain("https://aws.amazon.com/elasticloadbalancing/pricing/");
    // The Launch Stack button is NOT shipped: it needs a published
    // template URL that does not exist yet, and the guide says so
    // instead of carrying a placeholder link.
    expect(text).toMatch(/no\s+Launch Stack button/);
    expect(text).toContain("publishes `aws/cloudformation.yaml`");
    expect(text).not.toMatch(/\[!\[.*Launch.*\]\(.*\)\]\(.*templateURL.*\)/);
    // The fresh-account end-to-end test status is stated honestly.
    expect(text).toContain("Fresh-account end-to-end test");
    // The guide names no stale branches.
    expect(text).not.toMatch(/fix\/[a-z0-9-]+/);
    // No AGPL in the new files: the license is GPL-3.0.
    expect(text).not.toContain("AGPL");
    expect(text).not.toContain("Affero");
  });

  it("the template carries no AGPL or commercial-license text", () => {
    const file = template();
    expect(file).not.toContain("AGPL");
    expect(file).not.toContain("Affero");
    expect(file).not.toMatch(/commercial.license/i);
  });

  it("README documents the AWS path with no placeholder button", () => {
    const text = readme();
    expect(text).toContain("AWS");
    expect(text).toContain("docs/aws.md");
    expect(text).toContain("aws/cloudformation.yaml");
    expect(text).toMatch(/About\s+\$65 a month/);
    expect(text).toContain("documents survive redeploys");
    // No Launch Stack button until the owner publishes the
    // template to a public S3 URL - and no placeholder code in
    // any link the README ships.
    expect(text).not.toContain("templateURL");
    expect(text).not.toMatch(/<bucket>/);
    expect(existsSync(join(REPO_DIR, "aws", "cloudformation.yaml"))).toBe(
      true,
    );
  });
});
