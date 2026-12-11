// Railway Infrastructure as Code for SignSeen (#279).
//
// One file defines the whole project: the Django API, the Next.js web
// app, Postgres, Redis, the media volume, and the five daily lifecycle
// jobs as cron services. Apply it with the Railway CLI:
//
//   npm install railway     # one-time, so the CLI can evaluate this file
//   railway config plan     # preview the diff against the linked project
//   railway config apply    # apply it after reviewing the plan
//
// See docs/railway.md for the full guide, including the one-click
// template path, the environment variables, and the first-deploy order
// (generate domains, then redeploy the web service).
//
// This is Railway Infrastructure as Code (`.railway/railway.ts`), not
// Config as Code: `railway.json` / `railway.toml` are deprecated,
// new services cannot opt into them, and Railway stops reading them
// on 2027-01-01. Do not add a `railway.json` file; put service
// settings here instead.

import {
  defineRailway,
  github,
  postgres,
  preserve,
  project,
  redis,
  service,
  volume,
} from "railway/iac";

export default defineRailway(() => {
  const db = postgres("postgres");
  const cache = redis("redis");

  // Uploaded documents, evidence photos, and sealed PDFs live on this
  // volume, mounted at /app/media on the api service (MEDIA_ROOT).
  // 5 GB matches the premium storage cap; the free cap is 100 MB.
  // A volume attaches to one service only - the cron services below
  // cannot mount it (see docs/railway.md for what that means for the
  // two file-deleting jobs).
  const media = volume("media", { sizeMB: 5120 });

  // Values the deployer sets in Railway (dashboard, or template
  // prompts when deploying from the published template). preserve()
  // means this file never overwrites a value already set in Railway,
  // so a later apply cannot blank a secret set in the dashboard.
  // Unset means the app default applies; see docs/railway.md.
  const mailEnv = {
    EMAIL_BACKEND: preserve(),
    EMAIL_HOST: preserve(),
    EMAIL_PORT: preserve(),
    EMAIL_HOST_USER: preserve(),
    EMAIL_HOST_PASSWORD: preserve(),
    EMAIL_USE_TLS: preserve(),
    DEFAULT_FROM_EMAIL: preserve(),
  };
  const billingEnv = {
    STRIPE_SECRET_KEY: preserve(),
    STRIPE_PUBLISHABLE_KEY: preserve(),
    STRIPE_PRICE_ID_MONTHLY: preserve(),
    STRIPE_PRICE_ID_ANNUAL: preserve(),
    STRIPE_WEBHOOK_SECRET: preserve(),
  };

  // Settings every Django container shares: same database, cache,
  // mail, and billing configuration. The secret key is NOT shared
  // here - it is generated once on the api service, and the cron
  // services reference that same value (below), so webhook and
  // two-step secrets decrypt identically everywhere.
  const djangoEnv = {
    DJANGO_DEBUG: "0",
    DATABASE_URL: db.env.DATABASE_URL,
    REDIS_URL: cache.env.REDIS_URL,
    // Links in emails point at the web app, not the API.
    FRONTEND_URL: "https://${{web.RAILWAY_PUBLIC_DOMAIN}}",
    GOOGLE_OAUTH_CLIENT_ID: preserve(),
    ...mailEnv,
    ...billingEnv,
  };

  const api = service("api", {
    source: github("OriginDevIT/SignSeen", { rootDirectory: "backend" }),
    build: {
      builder: "DOCKERFILE",
      dockerfilePath: "Dockerfile",
      watchPatterns: ["backend/**"],
    },
    // Migrations run between build and deploy; a failed migration
    // stops the deploy instead of shipping a broken API.
    preDeploy: ["python manage.py migrate"],
    start:
      "gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --workers 2 --timeout 180",
    healthcheck: "/api/health/",
    healthcheckTimeout: 300,
    deploy: {
      restartPolicyType: "ON_FAILURE",
      restartPolicyMaxRetries: 10,
    },
    volumeMounts: {
      "/app/media": { ...media, backupSchedules: ["WEEKLY"] },
    },
    env: {
      ...djangoEnv,
      // Generated once per environment on the first apply, kept on
      // later applies. 50 characters, matching the self-hosting guide.
      // Written as a Railway expression, like the ${{...}} references
      // elsewhere in this file - Railway evaluates it at apply time.
      DJANGO_SECRET_KEY: "${{secret(50)}}",
      // Railway healthchecks arrive with Host: healthcheck.railway.app;
      // without that entry Django answers the check with 400 and the
      // deploy is marked failed while the app runs fine.
      DJANGO_ALLOWED_HOSTS:
        "${{RAILWAY_PUBLIC_DOMAIN}},healthcheck.railway.app",
      // TLS terminates at the Railway edge; trust its forwarded proto.
      DJANGO_BEHIND_TLS_PROXY: "1",
      DJANGO_HSTS_SECONDS: "31536000",
      CORS_ALLOWED_ORIGINS: "https://${{web.RAILWAY_PUBLIC_DOMAIN}}",
    },
  });

  const web = service("web", {
    source: github("OriginDevIT/SignSeen", { rootDirectory: "frontend" }),
    build: {
      builder: "DOCKERFILE",
      dockerfilePath: "Dockerfile",
      watchPatterns: ["frontend/**"],
    },
    start: "npm run start",
    healthcheck: "/",
    healthcheckTimeout: 120,
    deploy: {
      restartPolicyType: "ON_FAILURE",
      restartPolicyMaxRetries: 10,
    },
    env: {
      // Baked into the built site, so it must resolve before the
      // first build - see docs/railway.md for the first-deploy order.
      NEXT_PUBLIC_API_URL: "https://${{api.RAILWAY_PUBLIC_DOMAIN}}",
      NEXT_PUBLIC_GOOGLE_CLIENT_ID: preserve(),
      NEXT_PUBLIC_GHL_CHAT_WIDGET_ID: preserve(),
    },
  });

  // Daily lifecycle jobs (docs/self-hosting.md section 4). Each is a
  // cron service running the same backend image on its own schedule,
  // with the same environment as the API - including the API's secret
  // key, so stored webhook and two-step secrets decrypt. They share
  // the database and cache, but NOT the media volume (one service per
  // volume): the database half of cleanup_expired and
  // enforce_billing_lifecycle runs correctly, while their file deletes
  // no-op from a cron container - see docs/railway.md.
  const cronEnv = {
    ...djangoEnv,
    DJANGO_SECRET_KEY: api.env.DJANGO_SECRET_KEY,
    // Jobs serve no HTTP, but the app refuses to start with the
    // wildcard host list when DEBUG is off.
    DJANGO_ALLOWED_HOSTS: "localhost",
  };
  const backendSource = github("OriginDevIT/SignSeen", {
    rootDirectory: "backend",
  });
  const backendBuild = {
    builder: "DOCKERFILE" as const,
    dockerfilePath: "Dockerfile",
    watchPatterns: ["backend/**"],
  };
  const cron = (name: string, schedule: string, command: string) =>
    service(name, {
      source: backendSource,
      build: backendBuild,
      deploy: {
        cronSchedule: schedule,
        startCommand: command,
        restartPolicyType: "ON_FAILURE",
        restartPolicyMaxRetries: 3,
      },
      env: cronEnv,
    });

  const cleanupExpired = cron(
    "cleanup-expired",
    "15 3 * * *",
    "python manage.py cleanup_expired",
  );
  const sendExpiryAlerts = cron(
    "send-expiry-alerts",
    "30 3 * * *",
    "python manage.py send_expiry_alerts",
  );
  const sendSigningReminders = cron(
    "send-signing-reminders",
    "0 * * * *",
    "python manage.py send_signing_reminders",
  );
  const enforceBillingLifecycle = cron(
    "enforce-billing-lifecycle",
    "45 3 * * *",
    "python manage.py enforce_billing_lifecycle",
  );
  const processWebhookRetries = cron(
    "process-webhook-retries",
    "* * * * *",
    "python manage.py process_webhook_retries",
  );

  return project("signseen", {
    resources: [
      db,
      cache,
      media,
      api,
      web,
      cleanupExpired,
      sendExpiryAlerts,
      sendSigningReminders,
      enforceBillingLifecycle,
      processWebhookRetries,
    ],
  });
});
