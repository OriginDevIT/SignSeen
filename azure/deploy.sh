#!/usr/bin/env bash
# One-command deploy of the full SignSeen stack to Azure (#273).
#
# Usage (from a checkout of this repository, or from Cloud Shell
# after cloning it - see docs/azure.md section 1):
#
#   bash azure/deploy.sh <resource-group> [location]
#
# The resource group is created if it does not exist. The location
# defaults to eastus. The script prompts for the database password
# and the Django secret key unless they are already set as
# SIGNSEEN_DB_PASSWORD and SIGNSEEN_DJANGO_SECRET_KEY. Optional
# values (SMTP, Stripe, Google sign-in, Redis) are read from the
# environment when set - see docs/azure.md section 4 for the
# variable names - or left blank to take the app defaults.
#
# What it does, in order:
#   1. Creates the resource group.
#   2. Deploys azure/azuredeploy.json once with the default
#      (stand-in) images, so the Container Registry, the Container
#      Apps environment, the database, the storage, and Key Vault
#      exist, and reads the registry name and the two app URLs back
#      from the deployment outputs.
#   3. Builds and pushes the API image with `az acr build` - the
#      build runs in the registry, so no local Docker is needed.
#   4. Builds and pushes the real web image with NEXT_PUBLIC_API_URL
#      set to the API app URL from step 2.
#   5. Deploys the template again with the real images and the real
#      web URL, so the API builds links and allows CORS from the web
#      origin.
#   6. Runs database migrations as the signseen-migrate Container
#      Apps Job, waits for it to succeed, and prints the two app
#      URLs.
#
# The two deploys are unavoidable, not an oversight: the web image
# cannot be built until the API app has a URL (its
# NEXT_PUBLIC_API_URL is baked into the built site), and the API app
# cannot know the web URL until the web app exists. ARM templates
# have no build-from-repo step, so the images are built here with
# `az acr build`. Between the two deploys the apps run the public
# stand-in image and report unhealthy - the stand-in does not answer
# the health probes - and the every-minute webhook job fails a few
# runs; both heal on the second deploy. Do not send real signing
# requests until the second deploy lands.
#
# License: this file is part of SignSeen, licensed under the GNU
# General Public License v3.0 (GPL-3.0) - see LICENSE.
set -euo pipefail

RESOURCE_GROUP="${1:-}"
LOCATION="${2:-eastus}"

if [ -z "$RESOURCE_GROUP" ]; then
  echo "Usage: bash azure/deploy.sh <resource-group> [location]" >&2
  exit 1
fi

# The deployer needs the Azure CLI, signed in to the subscription
# the stack goes in. Cloud Shell has it; anywhere else, install it
# from https://learn.microsoft.com/cli/azure/install-azure-cli
# and run `az login` first.
if ! command -v az >/dev/null 2>&1; then
  echo "Missing required tool: az (the Azure CLI)" >&2
  exit 1
fi
if ! az account show >/dev/null 2>&1; then
  echo "No Azure subscription selected: run 'az login' first." >&2
  exit 1
fi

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

cd "$(dirname "$0")/.."

TEMPLATE="azure/azuredeploy.json"
DEPLOYMENT_NAME="signseen-azure-deploy"

# 1. The resource group.
az group create --name "$RESOURCE_GROUP" --location "$LOCATION" --output none

# Base parameters, plus the optional values when set in the
# environment. The names on the left are the environment variable
# names from docs/azure.md section 4; the ARM parameter names are
# the camelCase values on the right.
declare -A PARAM_NAMES=(
  [EMAIL_BACKEND]=emailBackend
  [EMAIL_HOST]=emailHost
  [EMAIL_PORT]=emailPort
  [EMAIL_HOST_USER]=emailHostUser
  [EMAIL_HOST_PASSWORD]=emailHostPassword
  [EMAIL_USE_TLS]=emailUseTls
  [DEFAULT_FROM_EMAIL]=defaultFromEmail
  [STRIPE_SECRET_KEY]=stripeSecretKey
  [STRIPE_PUBLISHABLE_KEY]=stripePublishableKey
  [STRIPE_PRICE_ID_MONTHLY]=stripePriceIdMonthly
  [STRIPE_PRICE_ID_ANNUAL]=stripePriceIdAnnual
  [STRIPE_WEBHOOK_SECRET]=stripeWebhookSecret
  [GOOGLE_OAUTH_CLIENT_ID]=googleOAuthClientId
  [REDIS_URL]=redisUrl
  [PREMIUM_STORAGE_BYTES]=premiumStorageBytes
)
PARAMS=(
  "dbPassword=$SIGNSEEN_DB_PASSWORD"
  "djangoSecretKey=$SIGNSEEN_DJANGO_SECRET_KEY"
)
for pair in EMAIL_BACKEND EMAIL_HOST EMAIL_PORT EMAIL_HOST_USER EMAIL_HOST_PASSWORD EMAIL_USE_TLS DEFAULT_FROM_EMAIL STRIPE_SECRET_KEY STRIPE_PUBLISHABLE_KEY STRIPE_PRICE_ID_MONTHLY STRIPE_PRICE_ID_ANNUAL STRIPE_WEBHOOK_SECRET GOOGLE_OAUTH_CLIENT_ID REDIS_URL PREMIUM_STORAGE_BYTES; do
  value="${!pair:-}"
  if [ -n "$value" ]; then
    PARAMS+=("${PARAM_NAMES[$pair]}=$value")
  fi
done

# 2. The full stack with the stand-in images. The registry,
# environment, database, storage, and Key Vault are created here,
# and the deployment outputs carry the registry name and the two
# app URLs back.
OUTPUTS="$(az deployment group create \
  --resource-group "$RESOURCE_GROUP" \
  --name "$DEPLOYMENT_NAME" \
  --template-file "$TEMPLATE" \
  --parameters "${PARAMS[@]}" \
  --query "properties.outputs.{acr:acrName.value, loginServer:acrLoginServer.value, api:apiUrl.value, web:webUrl.value}" \
  -o tsv)"
read -r ACR_NAME ACR_LOGIN_SERVER API_URL WEB_URL <<< "$OUTPUTS"
if [ -z "$ACR_NAME" ] || [ -z "$API_URL" ] || [ -z "$WEB_URL" ]; then
  echo "The template deploy did not return the expected outputs." >&2
  exit 1
fi

API_IMAGE="$ACR_LOGIN_SERVER/signseen/api:latest"
WEB_IMAGE="$ACR_LOGIN_SERVER/signseen/web:latest"

# 3. The API image. No build arguments: the API takes all of its
# configuration as runtime environment. The build runs in the
# registry, so no local Docker is needed.
(cd backend && az acr build --registry "$ACR_NAME" --image signseen/api:latest .)

# 4. The real web image. NEXT_PUBLIC_API_URL must name the real API
# origin - it is baked into the built site, so building before the
# API app exists bakes in the wrong origin and every API call
# fails. The two optional build arguments are passed only when the
# matching values are set.
WEB_BUILD_ARGS=(--build-arg "NEXT_PUBLIC_API_URL=$API_URL")
if [ -n "${GOOGLE_OAUTH_CLIENT_ID:-}" ]; then
  WEB_BUILD_ARGS+=(--build-arg "NEXT_PUBLIC_GOOGLE_CLIENT_ID=$GOOGLE_OAUTH_CLIENT_ID")
fi
if [ -n "${NEXT_PUBLIC_GHL_CHAT_WIDGET_ID:-}" ]; then
  WEB_BUILD_ARGS+=(--build-arg "NEXT_PUBLIC_GHL_CHAT_WIDGET_ID=$NEXT_PUBLIC_GHL_CHAT_WIDGET_ID")
fi
(cd frontend && az acr build --registry "$ACR_NAME" --image signseen/web:latest "${WEB_BUILD_ARGS[@]}" .)

# 5. The full stack again with the real images and the real web
# URL, so the API builds links and allows CORS from the web origin.
az deployment group create \
  --resource-group "$RESOURCE_GROUP" \
  --name "$DEPLOYMENT_NAME" \
  --template-file "$TEMPLATE" \
  --parameters "${PARAMS[@]}" \
  "apiImage=$API_IMAGE" "webImage=$WEB_IMAGE" "webUrl=$WEB_URL" \
  --output none

# 6. Migrations run as a one-off Container Apps Job execution, not
# in the serving containers: a failed migration must not take the
# serving revision down with it. The job must succeed before the
# app is usable - a fresh database has no tables until it runs.
EXECUTION="$(az containerapp job start --name signseen-migrate --resource-group "$RESOURCE_GROUP" --query name -o tsv)"
MIGRATED=0
for _ in $(seq 1 60); do
  STATUS="$(az containerapp job execution show --name signseen-migrate --resource-group "$RESOURCE_GROUP" --job-execution-name "$EXECUTION" --query properties.status -o tsv 2>/dev/null || true)"
  case "$STATUS" in
    Succeeded)
      MIGRATED=1
      break
      ;;
    Failed | Cancelled)
      echo "The signseen-migrate job ended with status $STATUS." >&2
      echo "Check its logs in Log Analytics, fix the cause, and start it again:" >&2
      echo "  az containerapp job start --name signseen-migrate --resource-group $RESOURCE_GROUP" >&2
      exit 1
      ;;
    *)
      sleep 10
      ;;
  esac
done
if [ "$MIGRATED" != "1" ]; then
  echo "Timed out waiting for the signseen-migrate job (execution $EXECUTION)." >&2
  echo "Check its status with:" >&2
  echo "  az containerapp job execution show --name signseen-migrate --resource-group $RESOURCE_GROUP --job-execution-name $EXECUTION" >&2
  exit 1
fi

echo
echo "SignSeen is deployed:"
echo "  Web app: $WEB_URL"
echo "  API:     $API_URL"
echo "Verify it with docs/azure.md section 5."
