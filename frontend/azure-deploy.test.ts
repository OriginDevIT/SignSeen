import { describe, expect, it } from "vitest";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

const FRONTEND_DIR = __dirname;
const REPO_DIR = join(__dirname, "..");

/**
 * One-click deploy to Azure (#273): the ARM template
 * (azure/azuredeploy.json), the deploy script (azure/deploy.sh),
 * the guide in docs/azure.md, and the README section must agree
 * with each other and with what the app actually needs.
 *
 * Four Azure facts shape this deploy and the assertions below.
 * ARM JSON is the template mechanism: the Deploy to Azure button
 * deploys ARM JSON only, not Bicep, so the template is one JSON
 * file. ARM templates have no build-from-repo step, so the
 * deployer builds and pushes the two images with `az acr build`
 * - the build runs in the registry, so no local Docker is needed.
 * NEXT_PUBLIC_API_URL is baked into the web image at build time,
 * so the web image is built only after the API app exists, and the
 * API learns the web URL on a second deploy. And the database is
 * reached over its public endpoint with password auth behind a
 * firewall rule that allows Azure services: the app reads one
 * DATABASE_URL string, so the template composes it into a Key
 * Vault secret instead of passing the password as a plain
 * environment value.
 */
describe("Azure deploy (#273)", () => {
  const templateText = () =>
    readFileSync(join(REPO_DIR, "azure", "azuredeploy.json"), "utf8");
  const template = () => JSON.parse(templateText());
  const script = () =>
    readFileSync(join(REPO_DIR, "azure", "deploy.sh"), "utf8");
  const guide = () => readFileSync(join(REPO_DIR, "docs", "azure.md"), "utf8");
  const readme = () => readFileSync(join(REPO_DIR, "README.md"), "utf8");
  const dockerfile = () =>
    readFileSync(join(FRONTEND_DIR, "Dockerfile"), "utf8");

  const resources = () => template().resources as any[];
  const resource = (type: string, name?: string) =>
    resources().find(
      (r) => r.type === type && (name === undefined || r.name === name),
    );
  const app = (name: string) =>
    resource("Microsoft.App/containerApps", name);
  const job = (name: string) => resource("Microsoft.App/jobs", name);

  it("the template is an ARM deployment template with a license note", () => {
    const file = template();
    expect(file.$schema).toContain(
      "schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json",
    );
    expect(file.contentVersion).toBe("1.0.0.0");
    expect(file.metadata.description).toContain("GPL-3.0");
    // The database password and the secret key are secureString
    // parameters, and no output carries either value back.
    expect(file.parameters.dbPassword.type).toBe("secureString");
    expect(file.parameters.djangoSecretKey.type).toBe("secureString");
    expect(JSON.stringify(file.outputs)).not.toContain("dbPassword");
    expect(JSON.stringify(file.outputs)).not.toContain(
      "djangoSecretKey",
    );
  });

  it("the template defines the API app: gunicorn, healthcheck, secret env", () => {
    const api = app("signseen-api");
    expect(api).toBeDefined();
    expect(api.apiVersion).toBe("2024-03-01");
    const container = api.properties.template.containers[0];
    // The command is a list, not one string: the API runs gunicorn
    // with two workers and a 180-second timeout, the same command
    // as the other one-click paths. Container Apps does not set
    // PORT, so gunicorn binds 0.0.0.0:8080.
    expect(container.command).toEqual([
      "gunicorn",
      "config.wsgi:application",
      "--bind",
      "0.0.0.0:8080",
      "--workers",
      "2",
      "--timeout",
      "180",
    ]);
    expect(container.resources).toEqual({ cpu: 1, memory: "2Gi" });
    expect(container.probes[0].type).toBe("Startup");
    expect(container.probes[0].httpGet.path).toBe("/api/health/");
    expect(container.probes[0].httpGet.port).toBe(8080);
    expect(api.properties.configuration.ingress.external).toBe(true);
    expect(api.properties.configuration.ingress.targetPort).toBe(8080);
    // TLS terminates at the Container Apps ingress, and ingress
    // always serves HTTPS, so secure cookies and HSTS are on
    // unconditionally - there is no plain-HTTP stack to flip them
    // for, unlike the AWS path.
    const env = JSON.stringify(template().variables.apiPlainEnv);
    expect(env).toContain("DJANGO_BEHIND_TLS_PROXY");
    expect(env).toContain("DJANGO_HSTS_SECONDS");
    expect(env).toContain("31536000");
    // The API builds links and allows CORS from the web origin.
    expect(env).toContain("FRONTEND_URL");
    expect(env).toContain("CORS_ALLOWED_ORIGINS");
    // The database URL and the secret key reach the container as
    // Key Vault references, never as plain values. The app points
    // at the shared appSecrets variable, which carries the two
    // keyVaultUrl entries.
    expect(api.properties.configuration.secrets).toBe(
      "[variables('appSecrets')]",
    );
    const appSecrets = JSON.stringify(template().variables.appSecrets);
    expect(appSecrets).toContain("keyVaultUrl");
    expect(appSecrets).toContain("database-url");
    expect(appSecrets).toContain("django-secret-key");
    expect(JSON.stringify(template().variables.secretEnv)).toContain(
      "secretRef",
    );
    expect(container.env).toBe(
      "[concat(variables('apiPlainEnv'), variables('secretEnv'))]",
    );
    // Explicit host list (the app refuses the wildcard when DEBUG
    // is off): the Container Apps suffix on the API, localhost on
    // the jobs. The startup probe needs no entry - /api/health/
    // answers without host validation.
    expect(env).toContain("DJANGO_ALLOWED_HOSTS");
    expect(env).toContain(".azurecontainerapps.io");
    expect(JSON.stringify(template().variables.jobPlainEnv)).toContain(
      "localhost",
    );
    // The image is pulled from the registry with the runtime
    // identity, and the app scales to zero. The identity is the
    // shared identityId variable, which names signseen-runtime.
    expect(
      api.properties.configuration.registries[0].identity,
    ).toBe("[variables('identityId')]");
    expect(template().variables.identityName).toBe("signseen-runtime");
    expect(template().variables.identityId).toContain("identityName");
    expect(api.properties.template.scale.minReplicas).toBe(0);
    expect(api.properties.template.scale.maxReplicas).toBe(10);
  });

  it("the template defines the web app with a build-time API URL", () => {
    const web = app("signseen-web");
    expect(web).toBeDefined();
    const container = web.properties.template.containers[0];
    expect(web.properties.configuration.ingress.targetPort).toBe(3000);
    expect(container.probes[0].httpGet.path).toBe("/");
    expect(container.probes[0].httpGet.port).toBe(3000);
    // 0.25 vCPU goes with 0.5Gi on the Consumption profile: memory
    // is always twice the vCPU count.
    expect(container.resources).toEqual({ cpu: 0.25, memory: "0.5Gi" });
    // NEXT_PUBLIC_API_URL is a build-time value baked into the
    // image; the web app carries no runtime environment, and no
    // command override either, so the stand-in image used on the
    // first deploy serves with its own CMD.
    expect(container).not.toHaveProperty("env");
    expect(container).not.toHaveProperty("command");
    expect(web.properties.configuration).not.toHaveProperty("secrets");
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

  it("the template provisions Flexible Server Postgres and an Azure Files media share", () => {
    const db = resource("Microsoft.DBforPostgreSQL/flexibleServers");
    expect(db).toBeDefined();
    expect(db.properties.version).toBe("16");
    expect(db.sku).toEqual({ name: "Standard_B1ms", tier: "Burstable" });
    expect(db.properties.storage.storageSizeGB).toBe(32);
    expect(db.properties.backup.backupRetentionDays).toBe(7);
    // The database is reached over its public endpoint with
    // password auth behind the allow-Azure-services firewall rule;
    // the template says so and names the hardening option in the
    // guide instead of pretending otherwise.
    const fw = resource(
      "Microsoft.DBforPostgreSQL/flexibleServers/firewallRules",
    );
    expect(fw.properties.startIpAddress).toBe("0.0.0.0");
    expect(fw.properties.endIpAddress).toBe("0.0.0.0");
    // Media lives in an Azure Files share mounted at MEDIA_ROOT,
    // so documents survive redeploys - the opposite of the
    // DigitalOcean path.
    const share = resource(
      "Microsoft.Storage/storageAccounts/fileServices/shares",
    );
    expect(share).toBeDefined();
    const envStorage = resource(
      "Microsoft.App/managedEnvironments/storages",
    );
    expect(envStorage.properties.azureFile.accessMode).toBe("ReadWrite");
    expect(envStorage.properties.azureFile.shareName).toBe(
      "[variables('shareName')]",
    );
    expect(template().variables.shareName).toBe("signseen-media");
    const api = app("signseen-api");
    expect(api.properties.template.volumes[0].storageType).toBe(
      "AzureFile",
    );
    expect(
      api.properties.template.containers[0].volumeMounts[0].mountPath,
    ).toBe("/app/media");
  });

  it("the template runs migrations as a job and the five jobs on their self-hosting schedules", () => {
    expect(job("signseen-migrate")).toBeDefined();
    expect(
      job("signseen-migrate").properties.configuration.triggerType,
    ).toBe("Manual");
    // Container Apps Jobs cron has five fields, evaluated in UTC;
    // the webhook job keeps its every-minute schedule here, unlike
    // DigitalOcean.
    for (const [name, schedule, command] of [
      ["signseen-cleanup-expired", "15 3 * * *", "cleanup_expired"],
      ["signseen-send-expiry-alerts", "30 3 * * *", "send_expiry_alerts"],
      [
        "signseen-send-signing-reminders",
        "0 * * * *",
        "send_signing_reminders",
      ],
      [
        "signseen-enforce-billing-lifecycle",
        "45 3 * * *",
        "enforce_billing_lifecycle",
      ],
      [
        "signseen-process-webhook-retries",
        "* * * * *",
        "process_webhook_retries",
      ],
    ] as const) {
      const j = job(name);
      expect(j).toBeDefined();
      expect(j.properties.configuration.triggerType).toBe("Schedule");
      expect(
        j.properties.configuration.scheduleTriggerConfig.cronExpression,
      ).toBe(schedule);
      expect(
        j.properties.template.containers[0].command,
      ).toEqual(["python", "manage.py", command]);
    }
    expect(
      job("signseen-migrate").properties.template.containers[0].command,
    ).toEqual(["python", "manage.py", "migrate"]);
    // Every job mounts the same media share as the API app, so the
    // file deletes in cleanup-expired and
    // enforce-billing-lifecycle actually delete the files.
    const cleanup = job("signseen-cleanup-expired");
    expect(
      cleanup.properties.template.containers[0].volumeMounts[0].mountPath,
    ).toBe("/app/media");
    // The runtime identity pulls the image and reads the secrets.
    expect(
      job("signseen-migrate").properties.configuration.registries[0]
        .identity,
    ).toBe("[variables('identityId')]");
    expect(template().variables.identityName).toBe("signseen-runtime");
    expect(
      job("signseen-migrate").properties.configuration.secrets,
    ).toBe("[variables('appSecrets')]");
  });

  it("the template stores the secrets in Key Vault with the right role grants", () => {
    const vault = resource("Microsoft.KeyVault/vaults");
    expect(vault).toBeDefined();
    expect(vault.properties.enableRbacAuthorization).toBe(true);
    const secrets = resources().filter(
      (r) => r.type === "Microsoft.KeyVault/vaults/secrets",
    );
    expect(secrets).toHaveLength(2);
    // AcrPull lets the runtime identity pull images; Key Vault
    // Secrets User lets it read the two secrets.
    const text = templateText();
    expect(text).toContain("7f951dda-4ed3-4680-a7df-24f7a05d0587");
    expect(text).toContain("4633458b-17de-408a-b874-0445c86b69e6");
  });

  it("the deploy script builds and pushes the images in the right order", () => {
    const file = script();
    expect(file).toContain("az deployment group create");
    expect(file).toContain("az acr build");
    // The build runs in the registry, so no local Docker is
    // needed and the script never calls docker directly.
    expect(file).not.toContain("docker build");
    expect(file).not.toContain("docker push");
    // The API image is built and pushed before the second deploy;
    // the web image is built after the API app exists, with
    // NEXT_PUBLIC_API_URL naming the real API origin.
    expect(file).toContain("NEXT_PUBLIC_API_URL");
    expect(file).toContain("apiUrl");
    expect(file).toContain("webUrl");
    // The stand-in web image is Microsoft's public helloworld
    // image, and the template defaults to it.
    expect(templateText()).toContain(
      "mcr.microsoft.com/azuredocs/containerapps-helloworld:latest",
    );
    // Migrations run as a one-off job execution, not in the
    // serving containers, and the script waits for it.
    expect(file).toContain("az containerapp job start --name signseen-migrate");
    expect(file).toContain("az containerapp job execution show");
    expect(file).toContain("Succeeded");
    // The script is strict and needs no placeholder: the resource
    // group comes from its argument.
    expect(file).toContain("set -euo pipefail");
    expect(file).toContain("az login");
  });

  it("docs/azure.md covers the database, storage, mail, jobs, limits, and costs", () => {
    const text = guide();
    expect(text).toContain("full stack");
    expect(text).toContain("azure/azuredeploy.json");
    // Database is Flexible Server Postgres; the smallest tier is named.
    expect(text).toContain("DATABASE_URL");
    expect(text).toContain("Flexible Server");
    expect(text).toContain("Standard_B1ms");
    // Storage is an Azure Files share and survives redeploys -
    // the opposite of the DigitalOcean binding limit.
    expect(text).toContain("MEDIA_ROOT");
    expect(text).toContain("Azure Files");
    expect(text).toContain("survive redeploy");
    // Mail needs an external SMTP account; without it signers get
    // no copies. Azure has no SMTP service bundled in this stack.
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
    // Limits and costs are documented, with pricing pointed at Azure.
    expect(text).toContain("$22");
    expect(text).toContain(
      "https://azure.microsoft.com/pricing/details/container-apps/",
    );
    expect(text).toContain(
      "https://azure.microsoft.com/pricing/details/postgresql/",
    );
    // The Deploy to Azure button is shipped with the real template
    // URL on main - not a placeholder - and the guide says it
    // starts working once the template lands on main, and that it
    // deploys the template only.
    expect(text).toContain("Deploy to Azure");
    expect(text).toContain(
      "https://portal.azure.com/#create/Microsoft.Template/uri/https%3A%2F%2Fraw.githubusercontent.com%2FOriginDevIT%2FSignSeen%2Fmain%2Fazure%2Fazuredeploy.json",
    );
    expect(text).toContain("deploys the template only");
    // The fresh-account end-to-end test status is stated honestly.
    expect(text).toContain("Fresh-account end-to-end test");
    // The guide names no stale branches.
    expect(text).not.toMatch(/fix\/[a-z0-9-]+/);
    // No AGPL in the new files: the license is GPL-3.0.
    expect(text).not.toContain("AGPL");
    expect(text).not.toContain("Affero");
  });

  it("the template and the script carry no AGPL or commercial-license text", () => {
    for (const file of [templateText(), script()]) {
      expect(file).not.toContain("AGPL");
      expect(file).not.toContain("Affero");
      expect(file).not.toMatch(/commercial.license/i);
    }
    expect(templateText()).toContain("GPL-3.0");
    expect(script()).toContain("GPL-3.0");
  });

  it("README documents the Azure path with the real Deploy button", () => {
    const text = readme();
    expect(text).toContain("Azure");
    expect(text).toContain("docs/azure.md");
    expect(text).toContain("azure/azuredeploy.json");
    expect(text).toMatch(/About\s+\$22 a month/);
    expect(text).toContain("documents survive redeploys");
    expect(text).toContain(
      "https://portal.azure.com/#create/Microsoft.Template/uri/https%3A%2F%2Fraw.githubusercontent.com%2FOriginDevIT%2FSignSeen%2Fmain%2Fazure%2Fazuredeploy.json",
    );
    // No placeholder code in any link the README ships (the
    // `<resource-group>` in the deploy command is a CLI argument,
    // not a link).
    expect(text).not.toMatch(/https?:\/\/[^ \n]*</);
    expect(existsSync(join(REPO_DIR, "azure", "azuredeploy.json"))).toBe(
      true,
    );
    expect(existsSync(join(REPO_DIR, "azure", "deploy.sh"))).toBe(true);
    expect(existsSync(join(REPO_DIR, "docs", "azure.md"))).toBe(true);
  });
});
