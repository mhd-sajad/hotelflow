#!/usr/bin/env bash
# Preview what main.bicep would create or change in rg-hotelflow-prod, without changing anything
# (`az deployment group what-if`). Run it in Azure Cloud Shell (Bash) from a clone of the repo:
#
#   git clone https://github.com/mhd-sajad/hotelflow && cd hotelflow && infra/azure/what-if.sh
#
# Secrets are placeholders: what-if never prints secure values, and nothing is deployed, so the
# real ones are not needed. Set API_IMAGE / WEB_IMAGE / CUSTOM_DOMAIN first to preview those.
set -euo pipefail
cd "$(dirname "$0")"

RESOURCE_GROUP="${RESOURCE_GROUP:-rg-hotelflow-prod}"
export API_IMAGE="${API_IMAGE:-ghcr.io/mhd-sajad/hotelflow-api:preview}"
export WEB_IMAGE="${WEB_IMAGE:-ghcr.io/mhd-sajad/hotelflow-web:preview}"
for name in PG_ADMIN_PASSWORD PG_APP_PASSWORD JWT_SECRET STAFF_PASSWORD GROQ_API_KEY \
  NVIDIA_API_KEY LANGFUSE_PUBLIC_KEY LANGFUSE_SECRET_KEY; do
  export "$name=${!name:-placeholder-not-deployed-0123456789abcdef}"
done

az deployment group what-if \
  --resource-group "$RESOURCE_GROUP" \
  --template-file main.bicep \
  --parameters main.bicepparam
