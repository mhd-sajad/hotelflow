#!/usr/bin/env bash
# Start one execution of a Container Apps Job, wait for it, print its logs, and exit non-zero
# unless it succeeded. Used by .github/workflows/deploy.yml (migrate job); also handy by hand:
#
#   infra/azure/run-job.sh caj-hotelflow-migrate        # needs `az login`
#
# RESOURCE_GROUP (default rg-hotelflow-prod), JOB_TIMEOUT_SECONDS (default 1500).
set -euo pipefail

job="${1:?usage: run-job.sh <job name>}"
rg="${RESOURCE_GROUP:-rg-hotelflow-prod}"
timeout="${JOB_TIMEOUT_SECONDS:-1500}"

name=$(az containerapp job start -g "$rg" -n "$job" --query name -o tsv --only-show-errors)
echo "execution: $name"

status=""
for _ in $(seq 1 $((timeout / 10))); do
  status=$(az containerapp job execution show -g "$rg" -n "$job" --job-execution-name "$name" \
    --query properties.status -o tsv --only-show-errors)
  echo "$(date -u +%H:%M:%S) $status"
  case "$status" in
    Succeeded|Failed|Stopped|Degraded) break ;;
  esac
  sleep 10
done

echo "::group::$job logs"
az containerapp job logs show -g "$rg" -n "$job" --execution "$name" --container "${CONTAINER:-${job#caj-hotelflow-}}" \
  --format text --only-show-errors 2>/dev/null \
  || echo "Logs not available here yet: Azure portal -> $job -> Execution history -> $name -> Console logs."
echo "::endgroup::"

if [ "$status" != "Succeeded" ]; then
  echo "::error::$job execution $name ended as '${status:-still running after ${timeout}s}'"
  exit 1
fi
