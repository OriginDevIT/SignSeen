#!/usr/bin/env bash
# One-command deploy of the full SignSeen stack to GCP (#272).
#
# Usage (from a checkout of this repository, or from Cloud Shell
# after cloning it - see docs/gcp.md section 1):
#
#   bash gcp/deploy.sh <project-id> [region]
#
# The project must exist with billing enabled. The script prompts
# for the database password and the Django secret key unless they
# are already set as SIGNSEEN_DB_PASSWORD and
# SIGNSEEN_DJANGO_SECRET_KEY. Optional values (SMTP, Stripe, Google
# sign-in, Redis) are read from the environment when set - see
# docs/gcp.md section 4 for the variable names - or left blank to
# take the app defaults.
#
# What it does, in order:
#   1. Enables the GCP APIs the stack uses.
#   2. Applies gcp/main.tf once, targeted at the Artifact Registry
#      repository, so the repository exists to push into.
#   3. Builds and pushes the API image.
#   4. Applies the full template with the API image and a stand-in
#      web image (Google's public hello image - a real image that
#      serves HTTP, so the web service is created healthy and gets
#      its URL). The API service is created with FRONTEND_URL still
#      at its localhost default in this step.
#   5. Builds the real web image with NEXT_PUBLIC_API_URL set to
#      the API service URL, and pushes it.
#   6. Applies the full template again with the real web image and
#      the real web URL, so the API builds links and allows CORS
#      from the web origin.
#   7. Runs database migrations as the signseen-migrate Cloud Run
#      Job, and prints the two service URLs.
#
# The two applies are unavoidable, not an oversight: the web image
# cannot be built until the API service has a URL, and the API
# service cannot know the web URL until the web service exists.
# Terraform is the template mechanism on GCP - Google ended support
# for Deployment Manager on 31 March 2026 - and there is no
# build-from-repo step in it, so the images are built here.
#
# License: this file is part of SignSeen, licensed under the GNU
# General Public License v3.0 (GPL-3.0) - see LICENSE.
set -euo pipefail

PROJECT_ID="${1:-${GOOGLE_CLOUD_PROJECT:-}}"
REGION="${2:-us-central1}"

if [ -z "$PROJECT_ID" ]; then
  echo "Usage: bash gcp/deploy.sh <project-id> [region]" >&2
  echo "Set GOOGLE_CLOUD_PROJECT instead of passing the project ID if you prefer." >&2
  exit 1
fi

# The deployer needs Terraform, the gcloud CLI, and Docker (Cloud
# Shell has all three).
for tool in terraform gcloud docker; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "Missing required tool: $tool" >&2
    exit 1
  fi
done

# Secrets: read from the environment when set, otherwise prompt.
# The database password is letters and numbers only - it is
# embedded in DATABASE_URL, so URL-reserved characters would break
# the connection string.
if [ -z "${SIGNSEEN_DB_PASSWORD:-}" ]; then
  read -rsp "Database password for the signseen user (letters and numbers only): " SIGNSEEN_DB_PASSWORD
  echo
fi
if [ -z "${SIGNSEEN_DJANGO_SECRET_KEY:-}" ]; then
  read -rsp "Django secret key (generate one first: python3 -c \"import secrets; print(secrets.token_urlsafe(50))\"): " SIGNSEEN_DJANGO_SECRET_KEY
  echo
fi
if [ -z "$SIGNSEEN_DB_PASSWORD" ] || [ -z "$SIGNSEEN_DJANGO_SECRET_KEY" ]; then
  echo "The database password and the Django secret key are both required." >&2
  exit 1
fi
case "$SIGNSEEN_DB_PASSWORD" in
  *[^A-Za-z0-9]*)
    echo "The database password must be letters and numbers only." >&2
    exit 1
    ;;
esac

REPO="$REGION-docker.pkg.dev/$PROJECT_ID/signseen"
API_IMAGE="$REPO/api:latest"
WEB_IMAGE="$REPO/web:latest"
# Google's public hello image, used as the stand-in web image on
# the first full apply so the web service is created healthy and
# gets its URL. Verified below with a pull before it is used.
STANDIN_IMAGE="us-docker.pkg.dev/cloudrun/container/hello:latest"

cd "$(dirname "$0")/.."

gcloud config set project "$PROJECT_ID"

gcloud services enable \
  run.googleapis.com \
  sqladmin.googleapis.com \
  cloudscheduler.googleapis.com \
  artifactregistry.googleapis.com \
  secretmanager.googleapis.com \
  storage.googleapis.com

cd gcp
terraform init

# Optional variables, passed through only when set in the
# environment. The names match docs/gcp.md section 4.
TF_VARS=(
  -var "project_id=$PROJECT_ID"
  -var "region=$REGION"
  -var "db_password=$SIGNSEEN_DB_PASSWORD"
  -var "django_secret_key=$SIGNSEEN_DJANGO_SECRET_KEY"
)
for pair in EMAIL_BACKEND EMAIL_HOST EMAIL_PORT EMAIL_HOST_USER EMAIL_HOST_PASSWORD EMAIL_USE_TLS DEFAULT_FROM_EMAIL STRIPE_SECRET_KEY STRIPE_PUBLISHABLE_KEY STRIPE_PRICE_ID_MONTHLY STRIPE_PRICE_ID_ANNUAL STRIPE_WEBHOOK_SECRET GOOGLE_OAUTH_CLIENT_ID REDIS_URL PREMIUM_STORAGE_BYTES; do
  lower="$(printf '%s' "$pair" | tr '[:upper:]' '[:lower:]')"
  value="${!pair:-}"
  if [ -n "$value" ]; then
    TF_VARS+=(-var "$lower=$value")
  fi
done

# 1. The Artifact Registry repository, so there is somewhere to
# push the images into.
terraform apply -auto-approve "${TF_VARS[@]}" \
  -target=google_artifact_registry_repository.containers

# 2. The API image. No build arguments: the API takes all of its
# configuration as runtime environment.
gcloud auth configure-docker "$REGION-docker.pkg.dev" --quiet
docker build -t "$API_IMAGE" backend
docker push "$API_IMAGE"

# 3. The full stack with the stand-in web image. The web service
# is created healthy (the hello image serves HTTP on the container
# port) and gets its URL; the API service is created with
# FRONTEND_URL still at its localhost default.
docker pull "$STANDIN_IMAGE"
terraform apply -auto-approve "${TF_VARS[@]}" \
  -var "api_image=$API_IMAGE" \
  -var "web_image=$STANDIN_IMAGE" \
  -var "web_url="

API_URL="$(terraform output -raw api_url)"
WEB_URL="$(terraform output -raw web_url)"

# 4. The real web image. NEXT_PUBLIC_API_URL must name the real API
# origin - it is baked into the built site, so building before the
# API service exists bakes in the wrong origin and every API call
# fails. The two optional build arguments are passed only when the
# matching values are set.
WEB_BUILD_ARGS=(--build-arg "NEXT_PUBLIC_API_URL=$API_URL")
if [ -n "${GOOGLE_OAUTH_CLIENT_ID:-}" ]; then
  WEB_BUILD_ARGS+=(--build-arg "NEXT_PUBLIC_GOOGLE_CLIENT_ID=$GOOGLE_OAUTH_CLIENT_ID")
fi
if [ -n "${NEXT_PUBLIC_GHL_CHAT_WIDGET_ID:-}" ]; then
  WEB_BUILD_ARGS+=(--build-arg "NEXT_PUBLIC_GHL_CHAT_WIDGET_ID=$NEXT_PUBLIC_GHL_CHAT_WIDGET_ID")
fi
docker build "${WEB_BUILD_ARGS[@]}" -t "$WEB_IMAGE" frontend
docker push "$WEB_IMAGE"

# 5. The full stack again with the real web image and the real web
# URL, so the API builds links and allows CORS from the web origin.
terraform apply -auto-approve "${TF_VARS[@]}" \
  -var "api_image=$API_IMAGE" \
  -var "web_image=$WEB_IMAGE" \
  -var "web_url=$WEB_URL"

# 6. Migrations run as a one-off Cloud Run Job execution, not in
# the serving containers: a failed migration must not take the
# serving revision down with it. The job must exit 0 before the
# app is usable - a fresh database has no tables until it runs.
gcloud run jobs execute signseen-migrate --region "$REGION" --wait

echo
echo "SignSeen is deployed:"
echo "  Web app: $WEB_URL"
echo "  API:     $API_URL"
echo "Verify it with docs/gcp.md section 5, then keep the Terraform"
echo "state file private - it holds the database password and the"
echo "Django secret key in plain text."
