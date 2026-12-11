# One-click deploy of the full SignSeen stack to GCP (#272).
#
# Terraform is the template mechanism on GCP: Google ended support for
# Deployment Manager on 31 March 2026, and it is switched off after
# 30 June 2027, so no Deployment Manager template is shipped here.
# Apply this file with `gcp/deploy.sh` (the one-command path, which
# builds and pushes the two images in the right order) or by hand -
# see docs/gcp.md. The file defines the whole stack in one project:
# the Django API and the Next.js web app as Cloud Run services, a
# Cloud SQL Postgres database, a Cloud Storage bucket mounted on the
# API tasks as the media volume, the five daily lifecycle jobs as
# Cloud Run Jobs triggered by Cloud Scheduler, and the Artifact
# Registry repositories the images are pushed to.
#
# Two GCP facts shape this file. Cloud Run has no build-from-repo
# step, so the deployer builds and pushes the two images first (the
# script does it); a service whose image has not been pushed yet
# cannot be created. And NEXT_PUBLIC_API_URL is baked into the web
# image at build time, so the web image is built only after the API
# service exists and its URL is known - the script applies this file
# twice, the second time with the real web image and web URL (see
# docs/gcp.md section 3 and the web_url variable below).
#
# Secrets: the database URL and the Django secret key are stored in
# Secret Manager and injected into containers as secret references,
# never as plain environment values. Terraform state holds those
# values in plain text, so keep the state file private (see
# docs/gcp.md section 7) and never commit it.
#
# License: this file is part of SignSeen, licensed under the GNU
# General Public License v3.0 (GPL-3.0) - see LICENSE.

terraform {
  required_version = ">= 1.5"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

variable "project_id" {
  description = "GCP project ID the stack is deployed into. Billing must be enabled on the project."
  type        = string
}

variable "region" {
  description = "GCP region for every regional resource in the stack."
  type        = string
  default     = "us-central1"
}

variable "api_image" {
  description = "Full Artifact Registry URI of the API image, for example us-central1-docker.pkg.dev/<project>/signseen/api:latest. Built and pushed by gcp/deploy.sh before the first apply."
  type        = string
}

variable "web_image" {
  description = "Full Artifact Registry URI of the web image. On the first apply this is a stand-in image (the script passes Google's public hello image) so the web service exists and has a URL; the second apply passes the real image, built with NEXT_PUBLIC_API_URL set to the API service URL."
  type        = string
}

variable "web_url" {
  description = "Public URL of the web service. Empty on the first apply: the API then falls back to its http://localhost:3000 default for FRONTEND_URL until the second apply, when the script passes the real web URL from the terraform output."
  type        = string
  default     = ""
}

variable "db_password" {
  description = "Password for the signseen database user. Letters and numbers only: it is embedded in DATABASE_URL, so URL-reserved characters would break the connection string."
  type        = string
  sensitive   = true
}

variable "django_secret_key" {
  description = "Django secret key, generated once per deployment. Never deploy with a placeholder."
  type        = string
  sensitive   = true
}

variable "email_backend" {
  description = "Django email backend. Console by default (mail is only logged); set to django.core.mail.backends.smtp.EmailBackend with email_host and friends for real mail."
  type        = string
  default     = "django.core.mail.backends.console.EmailBackend"
}

variable "email_host" {
  description = "SMTP host for real mail. Unset means no mail goes out."
  type        = string
  default     = ""
}

variable "email_port" {
  description = "SMTP port."
  type        = string
  default     = "587"
}

variable "email_host_user" {
  description = "SMTP username."
  type        = string
  default     = ""
}

variable "email_host_password" {
  description = "SMTP password."
  type        = string
  default     = ""
  sensitive   = true
}

variable "email_use_tls" {
  description = "Use TLS for SMTP (1) or not (0)."
  type        = string
  default     = "1"
}

variable "default_from_email" {
  description = "Sending address. Empty means the app default (SignSeen <hello@getsignseen.com>)."
  type        = string
  default     = ""
}

variable "stripe_secret_key" {
  description = "Stripe secret key. Empty means free-tier only."
  type        = string
  default     = ""
  sensitive   = true
}

variable "stripe_publishable_key" {
  description = "Stripe publishable key. Empty means free-tier only."
  type        = string
  default     = ""
}

variable "stripe_price_id_monthly" {
  description = "Stripe Price ID for the monthly premium plan."
  type        = string
  default     = ""
}

variable "stripe_price_id_annual" {
  description = "Stripe Price ID for the annual premium plan."
  type        = string
  default     = ""
}

variable "stripe_webhook_secret" {
  description = "Stripe webhook signing secret."
  type        = string
  default     = ""
  sensitive   = true
}

variable "google_oauth_client_id" {
  description = "Google OAuth client ID, the same value as NEXT_PUBLIC_GOOGLE_CLIENT_ID in the web image build. Empty means password-only sign-in."
  type        = string
  default     = ""
}

variable "redis_url" {
  description = "Connection string of a Memorystore or other Redis endpoint. Empty means the per-process cache fallback."
  type        = string
  default     = ""
}

variable "premium_storage_bytes" {
  description = "Premium storage cap in bytes. Empty means the app default (5 GB)."
  type        = string
  default     = ""
}

data "google_project" "project" {
  project_id = var.project_id
}

# APIs the stack uses. Cloud SQL, Scheduler, Artifact Registry,
# Secret Manager, and Cloud Storage are all enabled here so a fresh
# project needs no console step first.
resource "google_project_service" "run" {
  project            = var.project_id
  service            = "run.googleapis.com"
  disable_on_destroy = false
}

resource "google_project_service" "sqladmin" {
  project            = var.project_id
  service            = "sqladmin.googleapis.com"
  disable_on_destroy = false
}

resource "google_project_service" "cloudscheduler" {
  project            = var.project_id
  service            = "cloudscheduler.googleapis.com"
  disable_on_destroy = false
}

resource "google_project_service" "artifactregistry" {
  project            = var.project_id
  service            = "artifactregistry.googleapis.com"
  disable_on_destroy = false
}

resource "google_project_service" "secretmanager" {
  project            = var.project_id
  service            = "secretmanager.googleapis.com"
  disable_on_destroy = false
}

resource "google_project_service" "storage" {
  project            = var.project_id
  service            = "storage.googleapis.com"
  disable_on_destroy = false
}

# --- Container images -----------------------------------------------------

resource "google_artifact_registry_repository" "containers" {
  location      = var.region
  repository_id = "signseen"
  description   = "SignSeen API and web images."
  format        = "DOCKER"

  depends_on = [google_project_service.artifactregistry]
}

# --- Database ---------------------------------------------------------------
# Cloud SQL Postgres, smallest shared-core tier. Shared-core types
# are not covered by the Cloud SQL SLA. The instance has a public
# IPv4 address and password auth: Cloud Run reaches it over the
# public internet, and DATABASE_URL carries the address (see the
# database-url secret below). That is the binding limit of this
# template - anyone with the password can reach the database port,
# so use a generated password and rotate it if it leaks. The
# hardening option is the Cloud SQL Auth Proxy as a sidecar
# container, or a private IP behind a VPC connector; both are
# documented in docs/gcp.md Limits, not built here.

resource "google_sql_database_instance" "db" {
  name                = "signseen-db"
  database_version    = "POSTGRES_16"
  region              = var.region
  deletion_protection = true

  settings {
    tier              = "db-f1-micro"
    edition           = "ENTERPRISE"
    disk_size         = 10
    disk_type         = "PD_SSD"
    availability_type = "ZONAL"

    backup_configuration {
      enabled = true
    }

    ip_configuration {
      ipv4_enabled = true
      authorized_networks {
        name  = "cloud-run-anywhere"
        value = "0.0.0.0/0"
      }
    }
  }

  depends_on = [google_project_service.sqladmin]
}

resource "google_sql_database" "signseen" {
  name     = "signseen"
  instance = google_sql_database_instance.db.name
}

resource "google_sql_user" "signseen" {
  name     = "signseen"
  instance = google_sql_database_instance.db.name
  password = var.db_password
}

# --- Media storage ----------------------------------------------------------
# A Cloud Storage bucket mounted on the API tasks (and on the jobs)
# at MEDIA_ROOT, so uploaded documents, evidence photos, and sealed
# PDFs survive redeploys and restarts - unlike the DigitalOcean
# path, where they live on the container's ephemeral disk. The
# mount is Cloud Storage FUSE, so it is not a fully POSIX file
# system (no file locking); the app writes each document once and
# reads it back, which fits that limit.

resource "google_storage_bucket" "media" {
  name                        = "${var.project_id}-signseen-media"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  depends_on = [google_project_service.storage]
}

# --- Secrets ----------------------------------------------------------------
# DATABASE_URL is composed here from the instance address and the
# password, and stored as one secret: the app reads a single
# DATABASE_URL string, and a secret value cannot be composed from
# parts at container start. DJANGO_SECRET_KEY is stored as its own
# secret. Both are injected by reference (value_source), so the
# values never appear in the service definitions.

resource "google_secret_manager_secret" "database_url" {
  secret_id = "signseen-database-url"

  replication {
    auto {}
  }

  depends_on = [google_project_service.secretmanager]
}

resource "google_secret_manager_secret_version" "database_url" {
  secret      = google_secret_manager_secret.database_url.id
  secret_data = "postgres://signseen:${var.db_password}@${google_sql_database_instance.db.public_ip_address}:5432/signseen"
}

resource "google_secret_manager_secret" "django_secret_key" {
  secret_id = "signseen-django-secret-key"

  replication {
    auto {}
  }

  depends_on = [google_project_service.secretmanager]
}

resource "google_secret_manager_secret_version" "django_secret_key" {
  secret      = google_secret_manager_secret.django_secret_key.id
  secret_data = var.django_secret_key
}

# --- Service accounts -------------------------------------------------------

resource "google_service_account" "runtime" {
  account_id   = "signseen-runtime"
  display_name = "SignSeen runtime (Cloud Run services and jobs)"
  project      = var.project_id
}

resource "google_service_account" "scheduler" {
  account_id   = "signseen-scheduler"
  display_name = "SignSeen scheduler (Cloud Scheduler triggers for the jobs)"
  project      = var.project_id
}

# The runtime identity reads the two secrets and reads, writes,
# and deletes objects in the media bucket (the lifecycle jobs
# delete files, so read-only is not enough).
resource "google_secret_manager_secret_iam_member" "runtime_database_url" {
  secret_id = google_secret_manager_secret.database_url.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.runtime.email}"
}

resource "google_secret_manager_secret_iam_member" "runtime_django_secret_key" {
  secret_id = google_secret_manager_secret.django_secret_key.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.runtime.email}"
}

resource "google_storage_bucket_iam_member" "runtime_media" {
  bucket = google_storage_bucket.media.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.runtime.email}"
}

# The scheduler identity triggers the jobs. The grants follow
# Google's own sample for running Cloud Run jobs on a schedule
# (cloud.google.com/run/docs/samples/cloudrun-jobs-execute-jobs-on-schedule-parent-tag):
# roles/run.developer is the privilege that lets the identity start
# a job, and roles/iam.serviceAccountTokenCreator is what Cloud
# Scheduler needs to mint the OAuth token for the call. The
# per-job viewer binding below is from the same sample.
resource "google_project_iam_member" "scheduler_run_developer" {
  project = var.project_id
  role    = "roles/run.developer"
  member  = "serviceAccount:${google_service_account.scheduler.email}"
}

resource "google_project_iam_member" "scheduler_token_creator" {
  project = var.project_id
  role    = "roles/iam.serviceAccountTokenCreator"
  member  = "serviceAccount:${google_service_account.scheduler.email}"
}

# --- Shared container environment -------------------------------------------
# Plain (non-secret) environment for the API service and the jobs.
# DJANGO_ALLOWED_HOSTS names the Cloud Run domain suffix on the API
# (add a custom domain here when one is mapped) and localhost on
# the jobs, which serve no HTTP: the app refuses the wildcard when
# DEBUG is off, and /api/health/ answers without host validation,
# so Cloud Run's startup probe needs no entry. TWO_STEP_ENCRYPTION_KEY
# and WEBHOOK_ENCRYPTION_KEY are omitted on purpose: when unset,
# both are derived from DJANGO_SECRET_KEY, so the API service and
# the jobs decrypt identically.
locals {
  app_url = var.web_url != "" ? var.web_url : "http://localhost:3000"

  api_plain_env = {
    DJANGO_DEBUG            = "0"
    DJANGO_ALLOWED_HOSTS    = ".run.app"
    DJANGO_BEHIND_TLS_PROXY = "1"
    # Cloud Run always serves HTTPS (managed TLS on *.run.app), so
    # secure cookies and HSTS are on unconditionally - unlike the
    # AWS path, there is no plain-HTTP stack to flip them for.
    DJANGO_HSTS_SECONDS     = "31536000"
    FRONTEND_URL            = local.app_url
    CORS_ALLOWED_ORIGINS    = local.app_url
    EMAIL_BACKEND           = var.email_backend
    EMAIL_HOST              = var.email_host
    EMAIL_PORT              = var.email_port
    EMAIL_HOST_USER         = var.email_host_user
    EMAIL_HOST_PASSWORD     = var.email_host_password
    EMAIL_USE_TLS           = var.email_use_tls
    DEFAULT_FROM_EMAIL      = var.default_from_email
    STRIPE_SECRET_KEY       = var.stripe_secret_key
    STRIPE_PUBLISHABLE_KEY  = var.stripe_publishable_key
    STRIPE_PRICE_ID_MONTHLY = var.stripe_price_id_monthly
    STRIPE_PRICE_ID_ANNUAL  = var.stripe_price_id_annual
    STRIPE_WEBHOOK_SECRET   = var.stripe_webhook_secret
    GOOGLE_OAUTH_CLIENT_ID  = var.google_oauth_client_id
    REDIS_URL               = var.redis_url
    PREMIUM_STORAGE_BYTES   = var.premium_storage_bytes
  }

  # The jobs do not serve HTTP, so they set no CORS, proxy, or
  # HSTS variables - but they do carry FRONTEND_URL, because the
  # expiry-alert and reminder emails build their links from it.
  job_plain_env = {
    DJANGO_DEBUG            = "0"
    DJANGO_ALLOWED_HOSTS    = "localhost"
    FRONTEND_URL            = local.app_url
    EMAIL_BACKEND           = var.email_backend
    EMAIL_HOST              = var.email_host
    EMAIL_PORT              = var.email_port
    EMAIL_HOST_USER         = var.email_host_user
    EMAIL_HOST_PASSWORD     = var.email_host_password
    EMAIL_USE_TLS           = var.email_use_tls
    DEFAULT_FROM_EMAIL      = var.default_from_email
    STRIPE_SECRET_KEY       = var.stripe_secret_key
    STRIPE_PUBLISHABLE_KEY  = var.stripe_publishable_key
    STRIPE_PRICE_ID_MONTHLY = var.stripe_price_id_monthly
    STRIPE_PRICE_ID_ANNUAL  = var.stripe_price_id_annual
    STRIPE_WEBHOOK_SECRET   = var.stripe_webhook_secret
    REDIS_URL               = var.redis_url
  }

  api_secret_env = {
    DATABASE_URL = {
      secret  = google_secret_manager_secret.database_url.secret_id
      version = "latest"
    }
    DJANGO_SECRET_KEY = {
      secret  = google_secret_manager_secret.django_secret_key.secret_id
      version = "latest"
    }
  }
}

# --- API service ------------------------------------------------------------

resource "google_cloud_run_v2_service" "api" {
  name                = "signseen-api"
  location            = var.region
  deletion_protection = true
  ingress             = "INGRESS_TRAFFIC_ALL"

  template {
    # The media volume mount needs the second-generation execution
    # environment.
    execution_environment = "EXECUTION_ENVIRONMENT_GEN2"
    service_account       = google_service_account.runtime.email

    scaling {
      min_instance_count = 0
      max_instance_count = 10
    }

    volumes {
      name = "media"
      gcs {
        bucket    = google_storage_bucket.media.name
        read_only = false
      }
    }

    containers {
      image = var.api_image

      # The backend Dockerfile's own command runs the dev server;
      # production runs gunicorn, the same command as the other
      # one-click paths (2 workers, 180-second timeout). Cloud Run
      # sets PORT to the container port below, so gunicorn binds
      # 0.0.0.0:8080. Migrations do NOT run here: they run as the
      # signseen-migrate job (see below), so a failed migration
      # never takes the serving revision down with it.
      command = ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8080", "--workers", "2", "--timeout", "180"]

      ports {
        container_port = 8080
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "2Gi"
        }
      }

      startup_probe {
        http_get {
          path = "/api/health/"
          port = 8080
        }
      }

      volume_mounts {
        name       = "media"
        mount_path = "/app/media"
      }

      dynamic "env" {
        for_each = local.api_plain_env
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = local.api_secret_env
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = env.value.secret
              version = env.value.version
            }
          }
        }
      }
    }
  }

  traffic {
    type    = "TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST"
    percent = 100
  }

  depends_on = [
    google_project_service.run,
    google_sql_database.signseen,
    google_sql_user.signseen,
  ]
}

# The API is called directly by browsers on the web origin, so it
# is public. The web app is a separate service with its own URL;
# there is no shared ingress in this template.
resource "google_cloud_run_v2_service_iam_member" "api_public" {
  location = google_cloud_run_v2_service.api.location
  name     = google_cloud_run_v2_service.api.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# --- Web service ------------------------------------------------------------
# The Next.js app, production build. It carries no runtime
# environment: the only values the frontend needs are the
# NEXT_PUBLIC_* build arguments, baked into the image at build time
# (see docs/gcp.md section 3). The image is built after the API
# service exists, because NEXT_PUBLIC_API_URL must name the real
# API origin.

resource "google_cloud_run_v2_service" "web" {
  name                = "signseen-web"
  location            = var.region
  deletion_protection = true
  ingress             = "INGRESS_TRAFFIC_ALL"

  template {
    execution_environment = "EXECUTION_ENVIRONMENT_GEN2"
    service_account       = google_service_account.runtime.email

    scaling {
      min_instance_count = 0
      max_instance_count = 10
    }

    containers {
      image = var.web_image
      # No command override: the frontend Dockerfile's own CMD
      # (npm run start) serves the production build, and the
      # stand-in image used on the first apply (see the web_image
      # variable) serves with its own CMD. Overriding the command
      # here would break the stand-in revision.

      ports {
        container_port = 3000
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
      }

      startup_probe {
        http_get {
          path = "/"
          port = 3000
        }
      }
    }
  }

  traffic {
    type    = "TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST"
    percent = 100
  }

  depends_on = [google_project_service.run]
}

resource "google_cloud_run_v2_service_iam_member" "web_public" {
  location = google_cloud_run_v2_service.web.location
  name     = google_cloud_run_v2_service.web.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# --- Jobs -------------------------------------------------------------------
# Migrations run once, by hand, after the first deploy (the script
# runs it); the five lifecycle jobs run on Cloud Scheduler below.
# Every job mounts the same media bucket as the API service, so
# the two jobs that delete files - cleanup-expired and
# enforce-billing-lifecycle - actually delete the files.

resource "google_cloud_run_v2_job" "migrate" {
  name                = "signseen-migrate"
  location            = var.region
  deletion_protection = true

  template {
    template {
      service_account = google_service_account.runtime.email

      volumes {
        name = "media"
        gcs {
          bucket    = google_storage_bucket.media.name
          read_only = false
        }
      }

      containers {
        image   = var.api_image
        command = ["python", "manage.py", "migrate"]

        resources {
          limits = {
            cpu    = "1"
            memory = "1Gi"
          }
        }

        volume_mounts {
          name       = "media"
          mount_path = "/app/media"
        }

        dynamic "env" {
          for_each = local.job_plain_env
          content {
            name  = env.key
            value = env.value
          }
        }

        dynamic "env" {
          for_each = local.api_secret_env
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = env.value.secret
                version = env.value.version
              }
            }
          }
        }
      }
    }
  }

  depends_on = [
    google_project_service.run,
    google_sql_database.signseen,
    google_sql_user.signseen,
  ]
}

resource "google_cloud_run_v2_job" "cleanup_expired" {
  name                = "signseen-cleanup-expired"
  location            = var.region
  deletion_protection = true

  template {
    template {
      service_account = google_service_account.runtime.email

      volumes {
        name = "media"
        gcs {
          bucket    = google_storage_bucket.media.name
          read_only = false
        }
      }

      containers {
        image   = var.api_image
        command = ["python", "manage.py", "cleanup_expired"]

        resources {
          limits = {
            cpu    = "1"
            memory = "1Gi"
          }
        }

        volume_mounts {
          name       = "media"
          mount_path = "/app/media"
        }

        dynamic "env" {
          for_each = local.job_plain_env
          content {
            name  = env.key
            value = env.value
          }
        }

        dynamic "env" {
          for_each = local.api_secret_env
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = env.value.secret
                version = env.value.version
              }
            }
          }
        }
      }
    }
  }

  depends_on = [
    google_project_service.run,
    google_sql_database.signseen,
    google_sql_user.signseen,
  ]
}

resource "google_cloud_run_v2_job" "send_expiry_alerts" {
  name                = "signseen-send-expiry-alerts"
  location            = var.region
  deletion_protection = true

  template {
    template {
      service_account = google_service_account.runtime.email

      volumes {
        name = "media"
        gcs {
          bucket    = google_storage_bucket.media.name
          read_only = false
        }
      }

      containers {
        image   = var.api_image
        command = ["python", "manage.py", "send_expiry_alerts"]

        resources {
          limits = {
            cpu    = "1"
            memory = "1Gi"
          }
        }

        volume_mounts {
          name       = "media"
          mount_path = "/app/media"
        }

        dynamic "env" {
          for_each = local.job_plain_env
          content {
            name  = env.key
            value = env.value
          }
        }

        dynamic "env" {
          for_each = local.api_secret_env
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = env.value.secret
                version = env.value.version
              }
            }
          }
        }
      }
    }
  }

  depends_on = [
    google_project_service.run,
    google_sql_database.signseen,
    google_sql_user.signseen,
  ]
}

resource "google_cloud_run_v2_job" "send_signing_reminders" {
  name                = "signseen-send-signing-reminders"
  location            = var.region
  deletion_protection = true

  template {
    template {
      service_account = google_service_account.runtime.email

      volumes {
        name = "media"
        gcs {
          bucket    = google_storage_bucket.media.name
          read_only = false
        }
      }

      containers {
        image   = var.api_image
        command = ["python", "manage.py", "send_signing_reminders"]

        resources {
          limits = {
            cpu    = "1"
            memory = "1Gi"
          }
        }

        volume_mounts {
          name       = "media"
          mount_path = "/app/media"
        }

        dynamic "env" {
          for_each = local.job_plain_env
          content {
            name  = env.key
            value = env.value
          }
        }

        dynamic "env" {
          for_each = local.api_secret_env
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = env.value.secret
                version = env.value.version
              }
            }
          }
        }
      }
    }
  }

  depends_on = [
    google_project_service.run,
    google_sql_database.signseen,
    google_sql_user.signseen,
  ]
}

resource "google_cloud_run_v2_job" "enforce_billing_lifecycle" {
  name                = "signseen-enforce-billing-lifecycle"
  location            = var.region
  deletion_protection = true

  template {
    template {
      service_account = google_service_account.runtime.email

      volumes {
        name = "media"
        gcs {
          bucket    = google_storage_bucket.media.name
          read_only = false
        }
      }

      containers {
        image   = var.api_image
        command = ["python", "manage.py", "enforce_billing_lifecycle"]

        resources {
          limits = {
            cpu    = "1"
            memory = "1Gi"
          }
        }

        volume_mounts {
          name       = "media"
          mount_path = "/app/media"
        }

        dynamic "env" {
          for_each = local.job_plain_env
          content {
            name  = env.key
            value = env.value
          }
        }

        dynamic "env" {
          for_each = local.api_secret_env
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = env.value.secret
                version = env.value.version
              }
            }
          }
        }
      }
    }
  }

  depends_on = [
    google_project_service.run,
    google_sql_database.signseen,
    google_sql_user.signseen,
  ]
}

resource "google_cloud_run_v2_job" "process_webhook_retries" {
  name                = "signseen-process-webhook-retries"
  location            = var.region
  deletion_protection = true

  template {
    template {
      service_account = google_service_account.runtime.email

      volumes {
        name = "media"
        gcs {
          bucket    = google_storage_bucket.media.name
          read_only = false
        }
      }

      containers {
        image   = var.api_image
        command = ["python", "manage.py", "process_webhook_retries"]

        resources {
          limits = {
            cpu    = "1"
            memory = "1Gi"
          }
        }

        volume_mounts {
          name       = "media"
          mount_path = "/app/media"
        }

        dynamic "env" {
          for_each = local.job_plain_env
          content {
            name  = env.key
            value = env.value
          }
        }

        dynamic "env" {
          for_each = local.api_secret_env
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = env.value.secret
                version = env.value.version
              }
            }
          }
        }
      }
    }
  }

  depends_on = [
    google_project_service.run,
    google_sql_database.signseen,
    google_sql_user.signseen,
  ]
}

# --- Scheduled triggers -----------------------------------------------------
# Cloud Scheduler invokes each job through the Cloud Run Admin API
# (:run), with an OAuth token minted for the scheduler service
# account. Schedules are the exact self-hosting schedules from
# docs/self-hosting.md section 4 - including the webhook job every
# minute, which DigitalOcean cannot do (its shortest interval is
# 15 minutes).

resource "google_cloud_scheduler_job" "cleanup_expired" {
  name             = "signseen-cleanup-expired"
  description      = "Expired pending documents and orphan cleanup."
  schedule         = "15 3 * * *"
  time_zone        = "UTC"
  attempt_deadline = "320s"
  region           = var.region
  project          = var.project_id

  retry_config {
    retry_count = 3
  }

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.cleanup_expired.name}:run"
    body        = base64encode("{}")
    headers = {
      "Content-Type" = "application/json"
    }
    oauth_token {
      service_account_email = google_service_account.scheduler.email
    }
  }

  depends_on = [
    google_project_service.cloudscheduler,
    google_cloud_run_v2_job.cleanup_expired,
  ]
}

resource "google_cloud_scheduler_job" "send_expiry_alerts" {
  name             = "signseen-send-expiry-alerts"
  description      = "Expiring-soon alerts for premium senders."
  schedule         = "30 3 * * *"
  time_zone        = "UTC"
  attempt_deadline = "320s"
  region           = var.region
  project          = var.project_id

  retry_config {
    retry_count = 3
  }

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.send_expiry_alerts.name}:run"
    body        = base64encode("{}")
    headers = {
      "Content-Type" = "application/json"
    }
    oauth_token {
      service_account_email = google_service_account.scheduler.email
    }
  }

  depends_on = [
    google_project_service.cloudscheduler,
    google_cloud_run_v2_job.send_expiry_alerts,
  ]
}

resource "google_cloud_scheduler_job" "send_signing_reminders" {
  name             = "signseen-send-signing-reminders"
  description      = "Signing-deadline reminders (7d, 3d, 1d before the deadline)."
  schedule         = "0 * * * *"
  time_zone        = "UTC"
  attempt_deadline = "320s"
  region           = var.region
  project          = var.project_id

  retry_config {
    retry_count = 3
  }

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.send_signing_reminders.name}:run"
    body        = base64encode("{}")
    headers = {
      "Content-Type" = "application/json"
    }
    oauth_token {
      service_account_email = google_service_account.scheduler.email
    }
  }

  depends_on = [
    google_project_service.cloudscheduler,
    google_cloud_run_v2_job.send_signing_reminders,
  ]
}

resource "google_cloud_scheduler_job" "enforce_billing_lifecycle" {
  name             = "signseen-enforce-billing-lifecycle"
  description      = "Billing lifecycle: suspended 180d -> expired; expired 180d -> documents purged."
  schedule         = "45 3 * * *"
  time_zone        = "UTC"
  attempt_deadline = "320s"
  region           = var.region
  project          = var.project_id

  retry_config {
    retry_count = 3
  }

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.enforce_billing_lifecycle.name}:run"
    body        = base64encode("{}")
    headers = {
      "Content-Type" = "application/json"
    }
    oauth_token {
      service_account_email = google_service_account.scheduler.email
    }
  }

  depends_on = [
    google_project_service.cloudscheduler,
    google_cloud_run_v2_job.enforce_billing_lifecycle,
  ]
}

resource "google_cloud_scheduler_job" "process_webhook_retries" {
  name             = "signseen-process-webhook-retries"
  description      = "Webhook retries: failed deliveries retry with backoff."
  schedule         = "* * * * *"
  time_zone        = "UTC"
  attempt_deadline = "320s"
  region           = var.region
  project          = var.project_id

  retry_config {
    retry_count = 3
  }

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.process_webhook_retries.name}:run"
    body        = base64encode("{}")
    headers = {
      "Content-Type" = "application/json"
    }
    oauth_token {
      service_account_email = google_service_account.scheduler.email
    }
  }

  depends_on = [
    google_project_service.cloudscheduler,
    google_cloud_run_v2_job.process_webhook_retries,
  ]
}

# The per-job binding from Google's sample (see the scheduler
# service account comment above).
resource "google_cloud_run_v2_job_iam_member" "scheduler_cleanup_expired" {
  project  = var.project_id
  location = google_cloud_run_v2_job.cleanup_expired.location
  name     = google_cloud_run_v2_job.cleanup_expired.name
  role     = "roles/viewer"
  member   = "serviceAccount:${google_service_account.scheduler.email}"
}

resource "google_cloud_run_v2_job_iam_member" "scheduler_send_expiry_alerts" {
  project  = var.project_id
  location = google_cloud_run_v2_job.send_expiry_alerts.location
  name     = google_cloud_run_v2_job.send_expiry_alerts.name
  role     = "roles/viewer"
  member   = "serviceAccount:${google_service_account.scheduler.email}"
}

resource "google_cloud_run_v2_job_iam_member" "scheduler_send_signing_reminders" {
  project  = var.project_id
  location = google_cloud_run_v2_job.send_signing_reminders.location
  name     = google_cloud_run_v2_job.send_signing_reminders.name
  role     = "roles/viewer"
  member   = "serviceAccount:${google_service_account.scheduler.email}"
}

resource "google_cloud_run_v2_job_iam_member" "scheduler_enforce_billing_lifecycle" {
  project  = var.project_id
  location = google_cloud_run_v2_job.enforce_billing_lifecycle.location
  name     = google_cloud_run_v2_job.enforce_billing_lifecycle.name
  role     = "roles/viewer"
  member   = "serviceAccount:${google_service_account.scheduler.email}"
}

resource "google_cloud_run_v2_job_iam_member" "scheduler_process_webhook_retries" {
  project  = var.project_id
  location = google_cloud_run_v2_job.process_webhook_retries.location
  name     = google_cloud_run_v2_job.process_webhook_retries.name
  role     = "roles/viewer"
  member   = "serviceAccount:${google_service_account.scheduler.email}"
}

# --- Outputs ----------------------------------------------------------------

output "api_url" {
  description = "Public URL of the API service."
  value       = google_cloud_run_v2_service.api.uri
}

output "web_url" {
  description = "Public URL of the web app. Open this to use SignSeen."
  value       = google_cloud_run_v2_service.web.uri
}

output "media_bucket" {
  description = "Cloud Storage bucket holding uploaded documents."
  value       = google_storage_bucket.media.name
}

output "db_instance" {
  description = "Cloud SQL instance name."
  value       = google_sql_database_instance.db.name
}
